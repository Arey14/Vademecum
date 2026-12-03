import json
from datetime import datetime

from src.evaluacion import costos, reporte, velocidad
from src.evaluacion.casos_agente import agregar as agregar_casos
from src.evaluacion.resumenes import agregar as agregar_resumenes
from src.llm.config import ConfigProveedor
from src.treatment.models import LlmRun


def test_costos_por_modelo_y_tarea():
    runs = [LlmRun(tarea="extraer_evento", modelo="local:gpt-oss-20b", tokens_in=1000, tokens_out=100,
                   latencia_ms=ms, costo_usd=0.0001) for ms in (500, 700, 900)]
    runs.append(LlmRun(tarea="extraer_evento", modelo="local:gpt-oss-20b", ok=False, error="timeout"))
    runs.append(LlmRun(tarea="resumen_previo", modelo="groq:openai/gpt-oss-20b", tokens_in=3000, tokens_out=300,
                       latencia_ms=1200))
    filas = costos.resumir(runs, usd_mtok_in=0.1, usd_mtok_out=0.5)
    local = next(f for f in filas if f["modelo"].startswith("local"))
    assert local["llamadas"] == 4 and local["ok"] == 0.75 and local["latencia_ms_mediana"] == 700
    assert local["tokens_out_por_s"] == round(300 / 2.1, 1)
    assert local["usd_api_por_1000"] == round((1000 * 0.1 + 100 * 0.5) / 1e6 * 1000, 4)
    assert "| groq:openai/gpt-oss-20b | resumen_previo | 1 | 100 % |" in costos.a_markdown(filas)


class _RespuestaSSE:
    status_code = 200

    def __init__(self, lineas):
        self.lineas = lineas

    def iter_lines(self, decode_unicode=True):
        yield from self.lineas

    def __enter__(self):
        return self

    def __exit__(self, *a):
        pass


def test_velocidad_lee_el_streaming(monkeypatch):
    chunks = [{"choices": [{"delta": {"reasoning_content": "pienso"}}]},
              {"choices": [{"delta": {"content": "Hola"}}]},
              {"choices": [], "usage": {"prompt_tokens": 50, "completion_tokens": 20},
               "timings": {"prompt_per_second": 900.0, "predicted_per_second": 120.0}}]
    lineas = [f"data: {json.dumps(c)}" for c in chunks] + ["", "data: [DONE]"]
    enviado = {}

    def post(url, headers, json, stream, timeout):
        enviado.update(url=url, cuerpo=json)
        return _RespuestaSSE(lineas)

    monkeypatch.setattr(velocidad.requests, "post", post)
    cfg = ConfigProveedor(nombre="local", base_url="http://x/v1", modelo="m")
    m = velocidad.medir(cfg, [{"role": "user", "content": "hola"}])
    assert enviado["url"] == "http://x/v1/chat/completions" and enviado["cuerpo"]["stream"] is True
    assert m["tokens_out"] == 20 and m["tokens_in"] == 50
    assert m["llama_prompt_tokens_por_s"] == 900.0 and m["llama_generacion_tokens_por_s"] == 120.0
    assert m["ttft_ms"] <= m["total_ms"]


def test_reporte_junta_lo_que_hay(tmp_path):
    def guardar(nombre, d):
        (tmp_path / f"{nombre}_{datetime.now():%Y%m%d_%H%M%S}.json").write_text(json.dumps(d), encoding="utf-8")

    fila_res = {"palabras": 100, "adherencia_error_pp": 0.4, "adherencia_vs_verdad_pp": 5.0,
                "porcentajes_inventados": 0, "ids_inventados": 0, "cobertura_eventos": 0.5,
                "pasa_verificacion": True, "tokens_in": 2000, "fallo": False}
    guardar("resumenes_dev", {"metricas": {"digest": agregar_resumenes([{"digest": fila_res}], "digest")}})
    chequeos = {"pasa": True, "sin_dosis": True, "herramientas_requeridas": True}
    guardar("casos_agente", {"modelo": "local:gpt-oss-20b", "metricas": {
        "agente": agregar_casos([{"id": "F1", "agente": {"corte": "ok", "chequeos": chequeos}}], "agente")}})
    md = reporte.armar(tmp_path)
    assert "Sistema (digest + verificación)" in md and "| F1 | ✅ |" in md
    assert "Datos sintéticos (E7)\n\nSin corrida." in md
