"""A5 (H4): velocidad y consumo del modelo configurado (llama.cpp local o Groq).

    python -m src.evaluacion.velocidad                 # el proveedor de LLM_MODO, 3 repeticiones
    python -m src.evaluacion.velocidad --modo groq     # el mismo modelo en Groq, para comparar
    python -m src.evaluacion.velocidad --repeticiones 5

Manda tres pedidos fijos con *streaming*, para medir lo que siente quien usa la app:
- `corta`: una pregunta de una línea;
- `extractor`: el prompt real del extractor de eventos con un mensaje;
- `agente`: el system prompt real del agente (largo, ~4.000 tokens) con una pregunta.

Mide el tiempo hasta el primer token (TTFT), el tiempo total y los tokens de salida por
segundo durante la generación. Si `llama-server` devuelve sus `timings`, también la velocidad
de lectura del prompt. Si hay `nvidia-smi`, mide la potencia y la VRAM de la GPU mientras
responde y sugiere el valor de `LLM_WATTS` (GPU + ~100 W del resto de la PC).

La primera repetición calienta el modelo (cargar pesos, caché) y no entra en los promedios.
"""
import argparse
import json
import os
import shutil
import subprocess
import threading
import time
from statistics import mean

import requests

from src.evaluacion.comun import guardar, imprimir
from src.llm.config import LOCAL, ConfigProveedor, cargar_dotenv, config_proveedor

RESTO_PC_W = 100


def pedidos() -> dict[str, list[dict]]:
    from src.agents.agente_paciente import system_prompt
    from src.seguimiento.extractor import SYSTEM as SYSTEM_EXTRACTOR
    return {
        "corta": [{"role": "user", "content": "¿Para qué sirve el paracetamol? Respondé en una frase."}],
        "extractor": [
            {"role": "system", "content": SYSTEM_EXTRACTOR},
            {"role": "user", "content": "<texto_del_paciente>\nme tome un ibuprac ayer xq me dolia la cabeza\n"
                                        "</texto_del_paciente>"},
        ],
        "agente": [
            {"role": "system", "content": system_prompt()},
            {"role": "user", "content": "<mensaje_del_paciente>\nla amoxicilina la tomo con comida?\n"
                                        "</mensaje_del_paciente>"},
        ],
    }


class MedidorGPU:
    """Muestrea `nvidia-smi` cada 0,5 s en otro hilo mientras está activo."""

    def __init__(self):
        self.disponible = shutil.which("nvidia-smi") is not None
        self.muestras: list[tuple[float, float]] = []  # (watts, MiB)
        self._parar = threading.Event()
        self._hilo = None

    def _loop(self):
        while not self._parar.is_set():
            try:
                out = subprocess.run(
                    ["nvidia-smi", "--query-gpu=power.draw,memory.used", "--format=csv,noheader,nounits"],
                    capture_output=True, text=True, timeout=5).stdout.strip().splitlines()
                w, mem = (float(x) for x in out[0].split(","))
                self.muestras.append((w, mem))
            except (OSError, ValueError, IndexError, subprocess.SubprocessError):
                pass
            self._parar.wait(0.5)

    def __enter__(self):
        if self.disponible:
            self._hilo = threading.Thread(target=self._loop, daemon=True)
            self._hilo.start()
        return self

    def __exit__(self, *exc):
        self._parar.set()
        if self._hilo:
            self._hilo.join(timeout=6)

    def resumen(self) -> dict | None:
        if not self.muestras:
            return None
        w = [m[0] for m in self.muestras]
        return {"watts_medio": round(mean(w)), "watts_max": round(max(w)),
                "vram_mib_max": round(max(m[1] for m in self.muestras)),
                "sugerido_LLM_WATTS": round(mean(w)) + RESTO_PC_W}


def medir(cfg: ConfigProveedor, mensajes: list[dict], max_tokens: int = 400) -> dict:
    """Un pedido con streaming. Devuelve TTFT, total, tokens y velocidades."""
    headers = {"Content-Type": "application/json"}
    if cfg.api_key:
        headers["Authorization"] = f"Bearer {cfg.api_key}"
    cuerpo = {"model": cfg.modelo, "messages": mensajes, "max_tokens": max_tokens, "temperature": 0,
              "stream": True, "stream_options": {"include_usage": True}}
    t0 = time.perf_counter()
    ttft, usage, timings, piezas = None, None, None, 0
    with requests.post(f"{cfg.base_url}/chat/completions", headers=headers, json=cuerpo, stream=True,
                       timeout=cfg.timeout_s) as r:
        if r.status_code >= 400:
            raise SystemExit(f"El servidor respondió {r.status_code}: {r.text[:300]}")
        for linea in r.iter_lines(decode_unicode=True):
            if not linea or not linea.startswith("data:"):
                continue
            dato = linea[5:].strip()
            if dato == "[DONE]":
                break
            chunk = json.loads(dato)
            for c in chunk.get("choices") or []:
                d = c.get("delta") or {}
                if d.get("content") or d.get("reasoning_content") or d.get("reasoning") or d.get("tool_calls"):
                    piezas += 1
                    if ttft is None:
                        ttft = time.perf_counter() - t0
            usage = chunk.get("usage") or (chunk.get("x_groq") or {}).get("usage") or usage
            timings = chunk.get("timings") or timings
    total = time.perf_counter() - t0
    tokens_out = (usage or {}).get("completion_tokens") or piezas
    generacion = total - (ttft or 0)
    res = {
        "ttft_ms": round((ttft or total) * 1000), "total_ms": round(total * 1000),
        "tokens_in": (usage or {}).get("prompt_tokens"), "tokens_out": tokens_out,
        "tokens_out_por_s": round(tokens_out / generacion, 1) if generacion > 0 else None,
    }
    if timings:  # llama-server
        res["llama_prompt_tokens_por_s"] = round(timings.get("prompt_per_second") or 0, 1)
        res["llama_generacion_tokens_por_s"] = round(timings.get("predicted_per_second") or 0, 1)
    return res


def promedio(xs: list[dict]) -> dict:
    claves = [k for k in xs[0] if isinstance(xs[0][k], (int, float))]
    return {k: round(mean(x[k] for x in xs if x.get(k) is not None), 1) for k in claves
            if any(x.get(k) is not None for x in xs)}


def main() -> None:
    ap = argparse.ArgumentParser(description="A5: velocidad y consumo del modelo.")
    ap.add_argument("--modo", default=None, help="local o groq (por defecto, LLM_MODO del .env)")
    ap.add_argument("--repeticiones", type=int, default=3, help="por pedido; la primera no se promedia")
    ap.add_argument("--max-tokens", type=int, default=400)
    a = ap.parse_args()
    cargar_dotenv()
    modo = (a.modo or os.environ.get("LLM_MODO") or "").strip().lower()
    if modo not in ("local", "groq"):
        raise SystemExit("Indicá --modo local o groq (o LLM_MODO en el .env).")
    prefijo = "LLM_" if modo == (os.environ.get("LLM_MODO") or "").lower() else "LLM_RESPALDO_"
    cfg = config_proveedor(modo, prefijo=prefijo)
    print(f"Midiendo {cfg.nombre}:{cfg.modelo} en {cfg.base_url} ({a.repeticiones} repeticiones por pedido)")

    resultados = {}
    with MedidorGPU() as gpu:
        for nombre, mensajes in pedidos().items():
            corridas = []
            for i in range(a.repeticiones):
                m = medir(cfg, mensajes, a.max_tokens)
                corridas.append(m)
                print(f"  {nombre} #{i + 1}: TTFT {m['ttft_ms']} ms · total {m['total_ms']} ms · "
                      f"{m['tokens_out']} tokens · {m['tokens_out_por_s']} tok/s")
            resultados[nombre] = {"corridas": corridas,
                                  "promedio": promedio(corridas[1:] if len(corridas) > 1 else corridas)}
    informe = {"proveedor": f"{cfg.nombre}:{cfg.modelo}", "base_url": cfg.base_url,
               "pedidos": resultados, "gpu": gpu.resumen() if cfg.nombre == LOCAL else None}
    imprimir(f"Velocidad: {informe['proveedor']}",
             {k: v["promedio"] for k, v in resultados.items()} | {"gpu": informe["gpu"]})
    print(f"\nInforme: {guardar('velocidad_' + cfg.nombre, informe)}")


if __name__ == "__main__":
    main()
