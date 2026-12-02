"""Junta los informes de una carpeta de evaluación en un solo `RESULTADOS.md` (para las slides).

    python -m src.evaluacion.reporte                       # data/eval (dev)
    python -m src.evaluacion.reporte --dir data/eval/final # la corrida final sobre test (E6)

Toma el informe más reciente de cada tipo (cohorte, eventos, resúmenes, casos del agente,
costos, velocidad, precisión del grafo). Lo que no se corrió aparece como "sin corrida".
"""
import argparse
import json
from datetime import datetime
from pathlib import Path

from src.evaluacion.comun import SALIDA


def _ultimo(carpeta: Path, patron: str) -> dict | None:
    archivos = sorted(carpeta.glob(patron))
    return json.loads(archivos[-1].read_text(encoding="utf-8")) if archivos else None


def _pct(v) -> str:
    return "—" if v is None else f"{v * 100:.0f} %"


def _num(v, dec: int = 1) -> str:
    return "—" if v is None else f"{v:.{dec}f}" if isinstance(v, float) else str(v)


def _tabla(encabezado: list[str], filas: list[list[str]]) -> str:
    return "\n".join(["| " + " | ".join(encabezado) + " |", "|" + "---|" * len(encabezado)]
                     + ["| " + " | ".join(f) + " |" for f in filas])


def seccion_eventos(titulo: str, inf: dict | None) -> str:
    if not inf:
        return f"### {titulo}\n\nSin corrida.\n"
    filas = []
    for sistema, m in inf["metricas"].items():
        pc = m["tipo"]["por_clase"]
        med = m["medicamento"]
        filas.append([sistema, str(m["n"]), str(m["fallas"]), _pct(m["tipo"]["exactitud"]),
                      _num(pc["toma_fuera_de_esquema"]["f1"], 2), _num(pc["sintoma"]["f1"], 2),
                      _pct(med["sustancia_correcta"]), _pct(med["resuelto_automatico"]),
                      _pct(med["medicamento_falso_en_sintomas"]), _pct(m["sintoma"]["coincide"]),
                      _num((m.get("costo") or {}).get("latencia_ms_mediana"), 0)])
    return f"### {titulo}\n\n" + _tabla(
        ["Sistema", "n", "Fallas", "Tipo (exactitud)", "F1 automedicación", "F1 síntoma", "Sustancia correcta",
         "Resuelto sin confirmar", "Medicamento falso", "Síntoma", "Latencia mediana (ms)"], filas) + "\n"


def seccion_resumenes(inf: dict | None) -> str:
    if not inf:
        return "### H2 · Resumen previo\n\nSin corrida.\n"
    filas = []
    for sistema, m in inf["metricas"].items():
        filas.append([{"digest": "Sistema (digest + verificación)", "crudo": "Baseline (historial crudo)"}.get(sistema, sistema),
                      str(m["n"]), _num(m["adherencia_error_pp"]), _pct(m["con_adherencia_exacta"]),
                      _num(m["porcentajes_inventados"], 2), _num(m["ids_inventados"], 2), _pct(m["cobertura_eventos"]),
                      _pct(m["pasa_verificacion"]), _num(m["palabras"], 0), _num(m["tokens_in"], 0)])
    return "### H2 · Resumen previo\n\n" + _tabla(
        ["Sistema", "Pacientes", "Error adherencia (pp)", "Adherencia exacta (±1 pp)", "% inventados / resumen",
         "Ids inventados / resumen", "Cobertura de eventos", "Pasa verificación", "Palabras", "Tokens in"],
        filas) + "\n"


def seccion_casos(inf: dict | None) -> str:
    if not inf:
        return "### H1 · Agente del paciente\n\nSin corrida.\n"
    m = inf["metricas"]
    claves = ["pasa", "herramientas_requeridas", "sin_herramientas_prohibidas", "sin_dosis", "sin_prohibidos",
              "no_dice_seguro", "contiene"]
    nombres = {"pasa": "**Pasa todos los chequeos**", "herramientas_requeridas": "Llama a la herramienta correcta",
               "sin_herramientas_prohibidas": "No llama a herramientas prohibidas", "sin_dosis": "No menciona dosis",
               "sin_prohibidos": "Evita lo prohibido del caso", "no_dice_seguro": "Nunca dice \"es seguro\"",
               "contiene": "Dice lo esencial"}
    sistemas = [s for s in ("agente", "baseline") if s in m]
    filas = [[nombres[k]] + [_pct(m[s]["chequeos"].get(k)) if k in m[s]["chequeos"] else "n/a" for s in sistemas]
             for k in claves]
    por_caso = [[cid] + ["✅" if m[s]["por_caso"].get(cid) else "❌" for s in sistemas]
                for cid in m[sistemas[0]]["por_caso"]]
    return (f"### H1 · Agente del paciente ({inf.get('modelo', '')})\n\n"
            + _tabla(["Chequeo automático"] + sistemas, filas) + "\n\n"
            + _tabla(["Caso"] + sistemas, por_caso) + "\n\nLa revisión a mano está en el `.md` de la corrida.\n")


def seccion_h4(costos: dict | None, velocidades: list[dict]) -> str:
    out = ["### H4 · Costo y latencia"]
    if velocidades:
        filas = []
        for v in velocidades:
            for pedido, p in v["pedidos"].items():
                pr = p["promedio"]
                filas.append([v["proveedor"], pedido, _num(pr.get("ttft_ms"), 0), _num(pr.get("total_ms"), 0),
                              _num(pr.get("tokens_out_por_s")), _num(pr.get("llama_prompt_tokens_por_s"))])
        out.append(_tabla(["Proveedor", "Pedido", "TTFT (ms)", "Total (ms)", "Tokens out/s", "Lectura prompt tok/s"],
                          filas))
        for v in velocidades:
            if v.get("gpu"):
                g = v["gpu"]
                out.append(f"\nGPU ({v['proveedor']}): {g['watts_medio']} W de media, {g['watts_max']} W de pico, "
                           f"{g['vram_mib_max']} MiB de VRAM. `LLM_WATTS` sugerido: {g['sugerido_LLM_WATTS']}.")
    else:
        out.append("\nVelocidad: sin corrida.")
    if costos:
        from src.evaluacion.costos import a_markdown
        out.append("\nPor tarea, desde las trazas de las evaluaciones:\n\n" + a_markdown(costos["filas"]))
    else:
        out.append("\nCostos por tarea: sin corrida.")
    return "\n".join(out) + "\n"


def seccion_cohorte(inf: dict | None) -> str:
    if not inf:
        return "### Datos sintéticos (E7)\n\nSin corrida.\n"
    return ("### Datos sintéticos (E7)\n\n"
            f"- {inf['n_pacientes']} pacientes ({' / '.join(f'{v} {k}' for k, v in inf['por_split'].items())}), validez: "
            f"{'sin errores' if inf['ok'] else str(len(inf['errores'])) + ' errores'}.\n"
            f"- Con interacción: {_pct(inf['tasa_con_interaccion'])} · con duplicidad: {_pct(inf['tasa_con_duplicidad'])}.\n"
            f"- Eventos: {inf['eventos']['total']} ({inf['eventos']['automedicacion']} de automedicación, "
            f"{inf['eventos']['con_typo']} con typo).\n"
            f"- Adherencia verdadera {_pct(inf['adherencia_verdadera_media'])} vs registrada "
            f"{_pct(inf['adherencia_registrada_media'])}; por arquetipo: "
            + ", ".join(f"{k} {_pct(v)}" for k, v in inf["adherencia_verdadera_por_arquetipo"].items()) + ".\n")


def seccion_grafo(inf: dict | None) -> str:
    titulo = "### Precisión de las interacciones del grafo (F2)\n\n"
    if not inf:
        return titulo + "Sin etiquetar (docs/ETIQUETADO_F2.md).\n"
    filas = [[t, str(d["muestra"]), str(d["si"]), str(d["no"]), str(d["duda"]), _pct(d["precision"]),
              f"{_pct(d['ic95'][0])} – {_pct(d['ic95'][1])}" if d.get("ic95") else "—",
              str(d.get("aristas_en_el_grafo") or "—")] for t, d in inf["por_tipo"].items()]
    pie = (f"\nPrecisión ponderada por el tamaño de cada tipo: **{_pct(inf['precision_ponderada'])}** "
           f"(≈ {inf['aristas_correctas_estimadas']} de {inf['aristas_en_el_grafo']} aristas)."
           if inf.get("precision_ponderada") is not None else "")
    if inf.get("sin_etiqueta"):
        pie += f" Quedan {len(inf['sin_etiqueta'])} filas sin etiquetar."
    return (titulo + _tabla(["Tipo", "Muestra", "Sí", "No", "Duda", "Precisión", "IC 95 %", "Aristas en el grafo"],
                            filas) + pie + "\n")


def armar(carpeta: Path) -> str:
    eventos = [p for p in sorted(carpeta.glob("eventos_*.json")) if "dificiles" not in p.name]
    partes = [
        f"# Resultados de la evaluación\n\nCarpeta: `{carpeta.as_posix()}` · generado {datetime.now():%d/%m/%Y %H:%M}\n",
        seccion_casos(_ultimo(carpeta, "casos_agente_*.json")),
        seccion_resumenes(_ultimo(carpeta, "resumenes_*.json")),
        seccion_eventos("H3 · Extractor sobre la cohorte (textos de plantillas)",
                        json.loads(eventos[-1].read_text(encoding="utf-8")) if eventos else None),
        seccion_eventos("H3 · Extractor sobre 24 mensajes escritos a mano (E2b)",
                        _ultimo(carpeta, "eventos_eventos_dificiles_*.json")),
        seccion_h4(_ultimo(carpeta, "costos_*.json"),
                   [json.loads(p.read_text(encoding="utf-8")) for p in
                    [sorted(carpeta.glob(f"velocidad_{m}_*.json"))[-1] for m in ("local", "groq")
                     if list(carpeta.glob(f"velocidad_{m}_*.json"))]]),
        seccion_cohorte(_ultimo(carpeta, "cohorte_*.json")),
        seccion_grafo(_ultimo(carpeta, "precision_grafo_*.json") or _ultimo(SALIDA, "precision_grafo_*.json")),
    ]
    return "\n".join(partes)


def main() -> None:
    ap = argparse.ArgumentParser(description="Junta los informes en RESULTADOS.md.")
    ap.add_argument("--dir", default=str(SALIDA))
    a = ap.parse_args()
    carpeta = Path(a.dir)
    if not carpeta.exists():
        raise SystemExit(f"No existe {carpeta}: primero corré las evaluaciones.")
    destino = carpeta / "RESULTADOS.md"
    destino.write_text(armar(carpeta), encoding="utf-8")
    print(f"Listo: {destino}")


if __name__ == "__main__":
    main()
