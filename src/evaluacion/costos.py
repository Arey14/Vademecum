"""E5 (H4): costo y latencia por tarea y por proveedor, desde las trazas (`llm_run`).

    python -m src.evaluacion.costos                          # todas las trazas de data/eval/trazas.db
    python -m src.evaluacion.costos --desde 2026-12-02T18:00  # solo una corrida
    python -m src.evaluacion.costos --usd-mtok-in 0.075 --usd-mtok-out 0.30   # costo si se pagara la API

Cada evaluación (eventos, resumenes, casos_agente) registra sus llamadas en
`data/eval/trazas.db`. Correr la misma evaluación con `LLM_MODO=local` y con `LLM_MODO=groq`
(mismo modelo) da la comparación de H4: local contra API.

Por grupo (`proveedor:modelo` × tarea): llamadas, % ok, latencia mediana y p95, tokens de
entrada y salida medios, tokens de salida por segundo (de punta a punta, incluye la lectura
del prompt) y USD: el registrado (energía en local, 0 en Groq gratis) y, si se pasan precios,
lo que costaría por 1.000 llamadas en una API paga.
"""
import argparse
from datetime import datetime
from pathlib import Path
from statistics import median

from sqlmodel import Session, select

from src.evaluacion.comun import TRAZAS, guardar
from src.treatment.db import get_engine
from src.treatment.models import LlmRun


def _p95(xs: list[int]) -> int:
    xs = sorted(xs)
    return xs[min(len(xs) - 1, round(0.95 * (len(xs) - 1)))] if xs else 0


def resumir(runs: list[LlmRun], usd_mtok_in: float = 0.0, usd_mtok_out: float = 0.0) -> list[dict]:
    grupos: dict[tuple[str, str], list[LlmRun]] = {}
    for r in runs:
        grupos.setdefault((r.modelo, r.tarea), []).append(r)
    filas = []
    for (modelo, tarea), rs in sorted(grupos.items()):
        ok = [r for r in rs if r.ok]
        lat = [r.latencia_ms for r in ok]
        tin = sum(r.tokens_in for r in ok)
        tout = sum(r.tokens_out for r in ok)
        n_ok = len(ok) or 1
        api = (tin * usd_mtok_in + tout * usd_mtok_out) / 1e6
        filas.append({
            "modelo": modelo, "tarea": tarea, "llamadas": len(rs), "ok": round(len(ok) / len(rs), 3),
            "latencia_ms_mediana": round(median(lat)) if lat else None, "latencia_ms_p95": _p95(lat) or None,
            "tokens_in_medio": round(tin / n_ok), "tokens_out_medio": round(tout / n_ok),
            "tokens_out_por_s": round(tout / (sum(lat) / 1000), 1) if sum(lat) else None,
            "usd_registrado": round(sum(r.costo_usd for r in ok), 6),
            "usd_api_por_1000": round(api / n_ok * 1000, 4) if (usd_mtok_in or usd_mtok_out) else None,
        })
    return filas


def a_markdown(filas: list[dict]) -> str:
    cols = [("modelo", "Proveedor:modelo"), ("tarea", "Tarea"), ("llamadas", "Llamadas"), ("ok", "% ok"),
            ("latencia_ms_mediana", "Latencia mediana (ms)"), ("latencia_ms_p95", "p95 (ms)"),
            ("tokens_in_medio", "Tokens in"), ("tokens_out_medio", "Tokens out"),
            ("tokens_out_por_s", "Tokens out/s"), ("usd_registrado", "USD registrado"),
            ("usd_api_por_1000", "USD API / 1000")]
    out = ["| " + " | ".join(t for _, t in cols) + " |", "|" + "---|" * len(cols)]
    for f in filas:
        vals = []
        for k, _ in cols:
            v = f[k]
            vals.append("—" if v is None else f"{v * 100:.0f} %" if k == "ok" else str(v))
        out.append("| " + " | ".join(vals) + " |")
    return "\n".join(out)


def main() -> None:
    ap = argparse.ArgumentParser(description="E5: costo y latencia por tarea y proveedor.")
    ap.add_argument("--trazas", default=str(TRAZAS))
    ap.add_argument("--desde", default=None, help="solo trazas desde esta fecha (ISO, hora UTC)")
    ap.add_argument("--usd-mtok-in", type=float, default=0.0, help="precio de una API paga, USD por millón")
    ap.add_argument("--usd-mtok-out", type=float, default=0.0)
    a = ap.parse_args()
    if not Path(a.trazas).exists():
        raise SystemExit(f"No existe {a.trazas}: primero corré alguna evaluación (make eval-*).")
    engine = get_engine(a.trazas)
    with Session(engine) as s:
        q = select(LlmRun)
        if a.desde:
            q = q.where(LlmRun.creado_en >= datetime.fromisoformat(a.desde))
        runs = s.exec(q).all()
    engine.dispose()
    filas = resumir(runs, a.usd_mtok_in, a.usd_mtok_out)
    md = a_markdown(filas)
    print(md)
    ruta = guardar("costos", {"trazas": a.trazas, "desde": a.desde, "precios_api": [a.usd_mtok_in, a.usd_mtok_out],
                              "filas": filas})
    ruta.with_suffix(".md").write_text(md + "\n", encoding="utf-8")
    print(f"\nInforme: {ruta}")


if __name__ == "__main__":
    main()
