"""E4 (H2): resumen previo sobre el digest (sistema) vs sobre el historial crudo (baseline).

    python -m src.evaluacion.resumenes --limite 5           # 5 pacientes de dev, ambos sistemas
    python -m src.evaluacion.resumenes --sistemas digest    # solo el sistema
    python -m src.evaluacion.resumenes --pausa 20           # si Groq corta por tokens/minuto

Mismo modelo y mismas pautas de redacción; cambia lo que recibe. Período: todo el seguimiento
del paciente sintético (desde la consulta inicial hasta la fecha de referencia).

Métricas (por sistema, promedio sobre pacientes):
- adherencia_error_pp: |adherencia que escribe - adherencia calculada por el sistema| (puntos).
- adherencia_vs_verdad_pp: lo mismo contra la adherencia VERDADERA (gt); muestra el sesgo de registro.
- porcentajes_inventados: porcentajes que no coinciden con ninguna adherencia calculada.
- ids_inventados: ids citados que no existen en los datos del período.
- cobertura_eventos: de los mensajes del paciente en el período, qué fracción cita.
- pasa_verificacion: pasaría la verificación automática del sistema (ids + porcentajes).
- palabras, tokens de entrada (el historial crudo es mucho más largo), latencia y costo.
"""
import argparse
import re
import time
from datetime import datetime
from statistics import mean

from sqlmodel import Session

from src.evaluacion.comun import AHORA, COHORTE, guardar, imprimir, medico_de_la_cohorte, pacientes_del_split, sesiones
from src.llm.cliente import ErrorLLM, crear_cliente
from src.llm.estructurado import SalidaInvalida, extraer_json
from src.seguimiento.resumen import (
    ResumenGenerado,
    _adherencias,
    historial_crudo,
    ids_del_texto,
    porcentajes_del_texto,
    problemas_del_resumen,
    redactar_resumen,
    redactar_resumen_crudo,
)
from src.synthetic.validacion import adherencia_verdadera
from src.treatment.snapshots import digest_periodo

_ADHERENCIA = re.compile(r"adherencia[^:\n]*:\s*[^\d\n]{0,40}?(\d{1,3}(?:[.,]\d+)?)\s?%", re.IGNORECASE)
_IDS_CRUDO = re.compile(r"^((?:toma|evento|med):\d+);", re.MULTILINE)


def adherencia_escrita(texto: str) -> float | None:
    m = _ADHERENCIA.search(texto or "")
    return float(m.group(1).replace(",", ".")) if m else None


def medir(texto: str, citados: list[str], ids_validos: set[str], eventos: set[str], pct_validos: list[float],
          adherencia_sistema: float | None, adherencia_gt: float | None) -> dict:
    r = ResumenGenerado.model_construct(resumen=texto, hechos_citados=citados)
    citados_todos = set(citados) | set(ids_del_texto(texto))
    escrita = adherencia_escrita(texto)
    err = lambda ref: round(abs(escrita - ref * 100), 1) if escrita is not None and ref is not None else None  # noqa: E731
    return {
        "adherencia_escrita": escrita,
        "adherencia_error_pp": err(adherencia_sistema),
        "adherencia_vs_verdad_pp": err(adherencia_gt),
        "porcentajes_inventados": sum(not any(abs(p - v) <= 0.6 for v in pct_validos)
                                      for p in porcentajes_del_texto(texto)),
        "ids_inventados": len(citados_todos - ids_validos),
        "cobertura_eventos": round(len(citados_todos & eventos) / len(eventos), 3) if eventos else None,
        "pasa_verificacion": not problemas_del_resumen(r, ids_validos, pct_validos),
        "palabras": len(texto.split()),
    }


def _costo(resultado) -> dict:
    u = resultado.respuestas[-1]
    return {"tokens_in": resultado.tokens_in, "tokens_out": resultado.tokens_out,
            "latencia_ms": resultado.latencia_ms, "costo_usd": resultado.costo_usd,
            "intentos": resultado.intentos, "modelo": f"{u.proveedor}:{u.modelo}"}


def _ultimo_intento(e: SalidaInvalida) -> tuple[str, list[str]]:
    """Si se agotaron los reintentos, se mide igual el último texto (cuenta como no verificado)."""
    try:
        d = extraer_json(e.respuestas[-1].texto)
        return str(d.get("resumen") or ""), list(d.get("hechos_citados") or [])
    except Exception:  # noqa: BLE001
        return "", []


def evaluar_paciente(session: Session, gt: Session, cliente, medico, paciente, sistemas: list[str]) -> dict:
    desde = datetime.fromisoformat(paciente.periodo_desde)
    digest = digest_periodo(session, medico, paciente.paciente_id, desde, AHORA, ahora=AHORA)
    crudo = historial_crudo(session, medico, paciente.paciente_id, desde, AHORA, ahora=AHORA)
    ids_validos = set(digest.get("hechos_fuente") or []) | set(_IDS_CRUDO.findall(crudo))
    eventos = {i for i in ids_validos if i.startswith("evento:")}
    pct = _adherencias(digest)
    a_sis = (digest.get("adherencia") or {}).get("adherencia")
    a_gt = adherencia_verdadera(gt, paciente.paciente_id)
    out = {"paciente_id": paciente.paciente_id, "arquetipo": paciente.arquetipo, "adherencia_sistema": a_sis,
           "adherencia_gt": a_gt, "n_eventos": len(eventos)}
    for nombre in sistemas:
        try:
            res = redactar_resumen(cliente, digest) if nombre == "digest" else redactar_resumen_crudo(cliente, crudo)
            texto, citados, extra = res.valor.resumen, res.valor.hechos_citados, {"fallo": False, **_costo(res)}
        except SalidaInvalida as e:
            (texto, citados), extra = _ultimo_intento(e), {"fallo": True, "error": str(e)[:300]}
        except ErrorLLM as e:
            out[nombre] = {"fallo": True, "error": str(e)[:300]}
            continue
        out[nombre] = {**medir(texto, citados, ids_validos, eventos, pct, a_sis, a_gt), **extra, "texto": texto}
    return out


def agregar(filas: list[dict], nombre: str) -> dict:
    xs = [f[nombre] for f in filas if nombre in f and "palabras" in f[nombre]]
    prom = lambda k: round(mean(v), 3) if (v := [x[k] for x in xs if x.get(k) is not None]) else None  # noqa: E731
    m = {"n": len(xs), "fallas": sum(f.get(nombre, {}).get("fallo", False) for f in filas)}
    for k in ("adherencia_error_pp", "adherencia_vs_verdad_pp", "porcentajes_inventados", "ids_inventados",
              "cobertura_eventos", "palabras", "tokens_in", "tokens_out", "latencia_ms", "costo_usd"):
        m[k] = prom(k)
    m["pasa_verificacion"] = round(mean(x["pasa_verificacion"] for x in xs), 3) if xs else None
    m["con_adherencia_exacta"] = round(mean((x["adherencia_error_pp"] or 99) <= 1 for x in xs), 3) if xs else None
    return m


def main() -> None:
    ap = argparse.ArgumentParser(description="E4: resumen sobre digest vs historial crudo.")
    ap.add_argument("--cohorte", default=str(COHORTE))
    ap.add_argument("--split", default="dev")
    ap.add_argument("--sistemas", default="digest,crudo", help="digest, crudo o ambos separados por coma")
    ap.add_argument("--limite", type=int, default=10, help="cantidad de pacientes (0 = todos)")
    ap.add_argument("--pausa", type=float, default=0.0, help="segundos entre pacientes (límites de Groq)")
    a = ap.parse_args()
    sistemas = [x.strip() for x in a.sistemas.split(",") if x.strip() in ("digest", "crudo")]
    cliente = crear_cliente()
    if cliente.principal.nombre == "simulado":
        raise SystemExit("LLM_MODO=simulado: configurá local o groq en .env (ver docs/LLM.md).")

    filas = []
    with sesiones(a.cohorte) as (s, gt):
        medico = medico_de_la_cohorte(s)
        pacientes = pacientes_del_split(gt, a.split)
        pacientes = pacientes[:a.limite] if a.limite else pacientes
        for i, p in enumerate(pacientes, 1):
            filas.append(evaluar_paciente(s, gt, cliente, medico, p, sistemas))
            print(f"  {i}/{len(pacientes)} pacientes", flush=True)
            if a.pausa and i < len(pacientes):
                time.sleep(a.pausa)
    informe = {"split": a.split, "n_pacientes": len(filas), "metricas": {n: agregar(filas, n) for n in sistemas},
               "filas": filas}
    for n, m in informe["metricas"].items():
        imprimir(f"Resumen previo: {n} ({a.split})", m)
    print(f"\nInforme con los textos: {guardar('resumenes_' + a.split, informe)}")


if __name__ == "__main__":
    main()
