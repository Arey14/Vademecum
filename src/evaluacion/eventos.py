"""E2 (H3): extractor de eventos con LLM vs baseline de reglas, contra la verdad (`gt_evento`).

    python -m src.evaluacion.eventos                      # baseline + LLM sobre dev
    python -m src.evaluacion.eventos --sistemas baseline  # sin LLM (gratis, para probar)
    python -m src.evaluacion.eventos --limite 20 --pausa 2
    python -m src.evaluacion.eventos --textos data/casos/eventos_dificiles.jsonl   # E2b, escritos a mano

No escribe en la base de la cohorte: extrae y resuelve en memoria.

Métricas (por sistema):
- tipo: exactitud y P/R/F1 por clase (toma_fuera_de_esquema, sintoma).
- medicamento (solo eventos de automedicación): sustancia correcta (la de la verdad está entre
  las resueltas), producto exacto, resuelto automáticamente (sin pedir confirmación), y lo mismo
  restringido a los textos con typo.
- medicamento falso: en eventos que son solo síntoma, cuántas veces encontró un medicamento.
- síntoma: coincidencia difusa (rapidfuzz token_set_ratio ≥ 80) con el síntoma de la verdad.
- costo: tokens, latencia, USD, reintentos y fallas (solo LLM).
"""
import argparse
import json
import time
from collections import Counter
from pathlib import Path
from statistics import mean, median

from rapidfuzz import fuzz
from sqlmodel import Session, select

from src.evaluacion.comun import COHORTE, guardar, imprimir, pacientes_del_split, plano, prf, proporcion, sesiones
from src.llm.cliente import ClienteLLM, ErrorLLM, crear_cliente
from src.llm.estructurado import SalidaInvalida
from src.seguimiento.extractor import EventoResuelto, extraer_baseline, extraer_llm, resolver_medicamento
from src.synthetic.gt import GtEvento
from src.tools.buscador import buscar_medicamento
from src.treatment.models import EventoPaciente, Medicacion

UMBRAL_SINTOMA = 80
CLASES = ("toma_fuera_de_esquema", "sintoma", "duda", "otro")
TEXTOS_DIFICILES = Path("data/casos/eventos_dificiles.jsonl")


def esquema_de(session: Session, paciente_id: int) -> list[str]:
    meds = session.exec(select(Medicacion).where(Medicacion.paciente_id == paciente_id)).all()
    return [f"{m.producto_nombre} ({', '.join(m.principios_activos)})" for m in meds if m.origen.value == "medico"]


def fila(gt: GtEvento, texto: str, res: EventoResuelto | None, extra: dict | None = None) -> dict:
    """Compara una predicción con la verdad. `res=None` significa que el sistema falló."""
    f = {"evento_id": gt.evento_id, "texto": texto, "gt_tipo": gt.tipo, "gt_sustancia": gt.sustancia,
         "gt_producto": gt.producto_ref, "gt_sintoma": gt.sintoma, "con_typo": gt.con_typo, **(extra or {})}
    if res is None:
        return {**f, "fallo": True}
    e = res.extraido
    sust = {plano(x) for x in res.sustancias}
    f.update({
        "fallo": False, "tipo": e.tipo, "mencionado": e.medicamento_mencionado,
        "normalizado": e.medicamento_normalizado, "sintoma": e.sintoma, "producto": res.producto_ref,
        "sustancias": res.sustancias, "requiere_confirmacion": res.requiere_confirmacion,
        "tipo_ok": e.tipo == gt.tipo,
        "sustancia_ok": bool(gt.sustancia) and plano(gt.sustancia) in sust,
        "producto_ok": bool(gt.producto_ref) and res.producto_ref == gt.producto_ref,
        "auto_resuelto": bool(res.sustancias) and not res.requiere_confirmacion,
        "med_falso": gt.tipo == "sintoma" and bool(res.sustancias or e.medicamento_mencionado),
        "sintoma_score": fuzz.token_set_ratio(plano(e.sintoma), plano(gt.sintoma)) if gt.sintoma and e.sintoma else 0,
    })
    return f


def metricas(filas: list[dict]) -> dict:
    n = len(filas)
    ok = [f for f in filas if not f["fallo"]]
    por_clase = {}
    for c in CLASES:
        tp = sum(f["gt_tipo"] == c and f.get("tipo") == c for f in ok)
        fp = sum(f["gt_tipo"] != c and f.get("tipo") == c for f in ok)
        fn = sum(f["gt_tipo"] == c and f.get("tipo") != c for f in filas)  # una falla cuenta como error
        por_clase[c] = prf(tp, fp, fn)
    tomas = [f for f in filas if f["gt_tipo"] == "toma_fuera_de_esquema"]
    typo = [f for f in tomas if f["con_typo"]]
    con_sintoma = [f for f in filas if f["gt_sintoma"]]
    solo_sintoma = [f for f in filas if f["gt_tipo"] == "sintoma"]
    cuenta = lambda xs, k: sum(bool(f.get(k)) for f in xs)  # noqa: E731
    m = {
        "n": n,
        "fallas": n - len(ok),
        "tipo": {"exactitud": proporcion(cuenta(filas, "tipo_ok"), n), "por_clase": por_clase,
                 "confusion": dict(Counter(f"{f['gt_tipo']} -> {f.get('tipo', 'FALLA')}" for f in filas))},
        "medicamento": {
            "n": len(tomas),
            "sustancia_correcta": proporcion(cuenta(tomas, "sustancia_ok"), len(tomas)),
            "producto_exacto": proporcion(cuenta(tomas, "producto_ok"), len(tomas)),
            "resuelto_automatico": proporcion(cuenta(tomas, "auto_resuelto"), len(tomas)),
            "con_typo": {"n": len(typo), "sustancia_correcta": proporcion(cuenta(typo, "sustancia_ok"), len(typo))},
            "medicamento_falso_en_sintomas": proporcion(cuenta(solo_sintoma, "med_falso"), len(solo_sintoma)),
        },
        "sintoma": {
            "n": len(con_sintoma),
            "coincide": proporcion(sum(f.get("sintoma_score", 0) >= UMBRAL_SINTOMA for f in con_sintoma),
                                   len(con_sintoma)),
        },
    }
    lat = [f["latencia_ms"] for f in ok if f.get("latencia_ms") is not None]
    if lat:
        m["costo"] = {
            "tokens_in": sum(f["tokens_in"] for f in ok), "tokens_out": sum(f["tokens_out"] for f in ok),
            "usd_total": round(sum(f["costo_usd"] for f in ok), 6),
            "latencia_ms_mediana": median(lat), "latencia_ms_media": round(mean(lat)),
            "reintentos": sum(f["intentos"] - 1 for f in ok), "modelo": ok[0].get("modelo"),
        }
    return m


def correr_baseline(texto: str, esquema: list[str], buscar=buscar_medicamento):
    t0 = time.perf_counter()
    res = resolver_medicamento(extraer_baseline(texto, buscar), buscar)
    return res, {"ms_local": round((time.perf_counter() - t0) * 1000)}


def correr_llm(cliente: ClienteLLM, texto: str, esquema: list[str], buscar=buscar_medicamento):
    r = extraer_llm(cliente, texto, esquema)
    ultima = r.respuestas[-1]
    return resolver_medicamento(r.valor, buscar), {
        "tokens_in": r.tokens_in, "tokens_out": r.tokens_out, "latencia_ms": r.latencia_ms,
        "costo_usd": r.costo_usd, "intentos": r.intentos, "modelo": f"{ultima.proveedor}:{ultima.modelo}",
    }


def _correr(items: list[tuple[GtEvento, str, list[str]]], sistemas: dict, pausa_s: float = 0.0) -> dict:
    """`items`: (verdad, texto, esquema). `sistemas`: nombre -> fn(texto, esquema) -> (EventoResuelto, extra)."""
    filas = {nombre: [] for nombre in sistemas}
    for i, (v, texto, esquema) in enumerate(items, 1):
        for nombre, fn in sistemas.items():
            try:
                res, extra = fn(texto, esquema)
                filas[nombre].append(fila(v, texto, res, extra))
            except (SalidaInvalida, ErrorLLM) as e:
                filas[nombre].append(fila(v, texto, None, {"error": str(e)[:300]}))
        if pausa_s and "llm" in sistemas:
            time.sleep(pausa_s)
        if i % 10 == 0:
            print(f"  {i}/{len(items)} eventos", flush=True)
    return {"n_eventos": len(items), "metricas": {n: metricas(fs) for n, fs in filas.items()}, "filas": filas}


def evaluar(session: Session, gt: Session, sistemas: dict, split: str = "dev", limite: int | None = None,
            pausa_s: float = 0.0) -> dict:
    """Sobre los eventos de la cohorte sintética (textos de plantillas)."""
    ids = {p.paciente_id for p in pacientes_del_split(gt, split)}
    verdades = [e for e in gt.exec(select(GtEvento).order_by(GtEvento.evento_id)).all() if e.paciente_id in ids]
    verdades = verdades[:limite] if limite else verdades
    esquemas: dict[int, list[str]] = {}
    items = [(v, session.get(EventoPaciente, v.evento_id).texto_original,
              esquemas.setdefault(v.paciente_id, esquema_de(session, v.paciente_id))) for v in verdades]
    return {"split": split, **_correr(items, sistemas, pausa_s)}


def cargar_textos(ruta: str | Path = TEXTOS_DIFICILES) -> list[tuple[GtEvento, str, list[str]]]:
    """Mensajes escritos a mano con su verdad (E2b): uno por línea, con id, texto, esquema,
    tipo, sustancia y sintoma."""
    items = []
    for n, linea in enumerate(Path(ruta).read_text(encoding="utf-8").splitlines(), 1):
        if not linea.strip():
            continue
        d = json.loads(linea)
        v = GtEvento(evento_id=n, paciente_id=0, tipo=d["tipo"], sustancia=d.get("sustancia"),
                     sintoma=d.get("sintoma"), nombre_mencionado=d["id"], redactor="a_mano")
        items.append((v, d["texto"], d.get("esquema") or []))
    return items


def main() -> None:
    ap = argparse.ArgumentParser(description="E2: extractor LLM vs baseline contra gt_evento.")
    ap.add_argument("--cohorte", default=str(COHORTE))
    ap.add_argument("--split", default="dev")
    ap.add_argument("--sistemas", default="baseline,llm", help="baseline, llm o ambos separados por coma")
    ap.add_argument("--limite", type=int, default=None, help="evaluar solo los primeros N eventos")
    ap.add_argument("--pausa", type=float, default=0.0, help="segundos entre llamadas (límites de Groq)")
    ap.add_argument("--textos", default=None,
                    help=f"evaluar un set escrito a mano en vez de la cohorte (ej. {TEXTOS_DIFICILES})")
    a = ap.parse_args()

    pedidos = [x.strip() for x in a.sistemas.split(",") if x.strip()]
    sistemas = {}
    if "baseline" in pedidos:
        sistemas["baseline"] = correr_baseline
    if "llm" in pedidos:
        cliente = crear_cliente()
        if cliente.principal.nombre == "simulado":
            raise SystemExit("LLM_MODO=simulado: configurá local o groq en .env (ver docs/LLM.md).")
        sistemas["llm"] = lambda texto, esquema: correr_llm(cliente, texto, esquema)

    if a.textos:
        items = cargar_textos(a.textos)
        items = items[:a.limite] if a.limite else items
        informe, nombre_set = {"textos": a.textos, **_correr(items, sistemas, a.pausa)}, Path(a.textos).stem
    else:
        with sesiones(a.cohorte) as (s, gt):
            informe = evaluar(s, gt, sistemas, a.split, a.limite, a.pausa)
        nombre_set = a.split
    for nombre, m in informe["metricas"].items():
        imprimir(f"Extractor: {nombre} ({nombre_set})", m)
    print(f"\nInforme con el detalle por evento: {guardar('eventos_' + nombre_set, informe)}")


if __name__ == "__main__":
    main()
