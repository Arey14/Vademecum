"""F2 (H-06, L2 del PLAN): precisión de las interacciones del grafo, sobre una muestra revisada a mano.

    python -m src.evaluacion.precision_grafo muestra     # arma la planilla para etiquetar
    python -m src.evaluacion.precision_grafo calcular    # calcula la precisión con las etiquetas

El 75 % de las 19.087 aristas `sustancia_interaccion` sale de propagar interacciones por
clase terapéutica, y nunca se midió cuántas son ciertas (HALLAZGOS H-06).

**Muestra.** Son 100 aristas, estratificadas por cómo se generaron: clase, directa y
contraindicación. La semilla es fija, así que siempre sale la misma muestra. Para cada arista,
la planilla trae lo que se necesita para juzgarla sin abrir la base: el `detalle` guardado y las
oraciones de las dos monografías (interacciones y contraindicaciones) que nombran a la otra
sustancia. Las personas completan `etiqueta` con `si`, `no` o `duda`, siguiendo
docs/ETIQUETADO_F2.md.

**Precisión.** Se calcula por estrato, con un intervalo de Wilson del 95 %, y en total
ponderando cada estrato por su tamaño real en el grafo: la muestra sobrerrepresenta los
estratos chicos a propósito. Las `duda` se informan aparte y no cuentan.
"""
import argparse
import csv
import math
import random
import re
import sqlite3
import unicodedata
from pathlib import Path

from src.config import GRAPH_DB_PATH
from src.evaluacion.comun import guardar, imprimir

PLANILLA = Path("data/etiquetado/F2_muestra_interacciones.csv")
SEMILLA = 2026
CUOTAS = {"clase": 40, "directa": 40, "contraindicacion": 20}
COLUMNAS = ["n", "tipo", "origen", "destino", "clase_declarada", "accion_terapeutica_destino", "detalle",
            "evidencia_en_origen", "evidencia_en_destino", "etiqueta", "revisor", "comentario"]
_VACIAS = {"de", "del", "la", "las", "los", "no", "y", "o", "con", "para", "por", "clinica", "precaucion"}
ETIQUETAS = {"si", "no", "duda"}


def tipo_de(detalle: str | None) -> str:
    d = (detalle or "").lstrip()
    if d.startswith("[Interacci"):
        return "clase"
    if d.startswith("[Contra"):
        return "contraindicacion"
    return "directa"


def _plano(s: str | None) -> str:
    s = unicodedata.normalize("NFD", (s or "").lower())
    return "".join(c for c in s if unicodedata.category(c) != "Mn")


def clase_declarada(detalle: str | None) -> str:
    m = re.match(r"\s*\[Interacci[oó]n de Clase:\s*([^\]]+)\]", detalle or "")
    return m.group(1).strip() if m else ""


def claves_de_clase(clase: str) -> set[str]:
    """Palabras de la clase para buscarla en el texto: 'AINEs (Antiinflamatorios No Esteroideos)' → aine, antiinflamatorio…"""
    palabras = re.findall(r"[a-z]+", _plano(clase))
    return {w[:-1] if w.endswith("s") else w for w in palabras if len(w) >= 4 and w not in _VACIAS}


def oraciones_con(texto: str | None, claves: set[str], max_oraciones: int = 3) -> str:
    if not texto or not claves:
        return ""
    oraciones = re.split(r"(?<=[.;])\s+", texto.replace("\n", " "))
    elegidas = [o.strip() for o in oraciones if any(k and k in _plano(o) for k in claves)]
    return " … ".join(elegidas[:max_oraciones])[:900]


def oraciones_que_nombran(texto: str | None, nombre: str, max_oraciones: int = 3) -> str:
    """Las oraciones de `texto` que mencionan `nombre` (o su primera palabra, si es compuesto)."""
    claves = {_plano(nombre)} if nombre.strip() else set()
    primera = _plano(nombre).split()[0] if nombre.strip() else ""
    if len(primera) >= 6:
        claves.add(primera)
    return oraciones_con(texto, claves, max_oraciones)


def evidencia_en_origen(texto: str | None, destino: str, clase: str) -> str:
    """Oraciones del origen que nombran al destino; si no hay y la arista es por clase, las que nombran la clase."""
    directa = oraciones_que_nombran(texto, destino)
    if directa or not clase:
        return directa
    por_clase = oraciones_con(texto, claves_de_clase(clase))
    return f"(no nombra a {destino}; sobre la clase:) {por_clase}" if por_clase else ""


def armar_muestra(db_path: str | Path = GRAPH_DB_PATH, cuotas: dict[str, int] = CUOTAS,
                  semilla: int = SEMILLA) -> tuple[list[dict], dict[str, int]]:
    con = sqlite3.connect(f"file:{Path(db_path).as_posix()}?mode=ro", uri=True)
    try:
        aristas = con.execute("SELECT sustancia_origen, sustancia_destino, detalle FROM sustancia_interaccion "
                              "ORDER BY sustancia_origen, sustancia_destino").fetchall()
        textos, acciones = {}, {}
        for n, i, c, acc in con.execute(
                "SELECT nombre, interacciones, contraindicaciones, accion_therapeutica FROM sustancias"):
            textos[n] = (i or "") + " " + (c or "")
            acciones[n] = (acc or "").strip()
    finally:
        con.close()
    por_tipo: dict[str, list[tuple]] = {}
    for a in aristas:
        por_tipo.setdefault(tipo_de(a[2]), []).append(a)
    tamanos = {t: len(v) for t, v in por_tipo.items()}
    rng = random.Random(semilla)
    filas = []
    for tipo, cuota in cuotas.items():
        for origen, destino, detalle in rng.sample(por_tipo.get(tipo, []), min(cuota, tamanos.get(tipo, 0))):
            clase = clase_declarada(detalle)
            filas.append({
                "tipo": tipo, "origen": origen, "destino": destino, "clase_declarada": clase,
                "accion_terapeutica_destino": acciones.get(destino, "")[:200], "detalle": (detalle or "")[:600],
                "evidencia_en_origen": evidencia_en_origen(textos.get(origen), destino, clase),
                "evidencia_en_destino": oraciones_que_nombran(textos.get(destino), origen),
                "etiqueta": "", "revisor": "", "comentario": "",
            })
    rng.shuffle(filas)  # que el tipo no condicione a quien etiqueta
    for i, f in enumerate(filas, 1):
        f["n"] = i
    return filas, tamanos


def escribir_planilla(filas: list[dict], ruta: Path) -> None:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    # utf-8-sig y ";" para que Excel en castellano la abra bien; Google Sheets también la lee.
    with ruta.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNAS, delimiter=";")
        w.writeheader()
        w.writerows({k: f.get(k, "") for k in COLUMNAS} for f in filas)


def leer_planilla(ruta: Path) -> list[dict]:
    texto = ruta.read_text(encoding="utf-8-sig")
    delim = ";" if texto.splitlines()[0].count(";") >= texto.splitlines()[0].count(",") else ","
    return list(csv.DictReader(texto.splitlines(), delimiter=delim))


def wilson(aciertos: int, n: int, z: float = 1.96) -> tuple[float, float] | None:
    if n == 0:
        return None
    p = aciertos / n
    centro = (p + z * z / (2 * n)) / (1 + z * z / n)
    margen = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return round(max(0.0, centro - margen), 3), round(min(1.0, centro + margen), 3)


def calcular(filas: list[dict], tamanos: dict[str, int]) -> dict:
    por_tipo = {}
    sin_etiqueta = [f["n"] for f in filas if _plano(f.get("etiqueta")).strip() not in ETIQUETAS]
    for tipo in sorted({f["tipo"] for f in filas}):
        fs = [f for f in filas if f["tipo"] == tipo]
        et = [_plano(f.get("etiqueta")).strip() for f in fs]
        si, no, duda = et.count("si"), et.count("no"), et.count("duda")
        por_tipo[tipo] = {"muestra": len(fs), "si": si, "no": no, "duda": duda,
                          "precision": round(si / (si + no), 3) if si + no else None,
                          "ic95": wilson(si, si + no), "aristas_en_el_grafo": tamanos.get(tipo)}
    con_dato = {t: d for t, d in por_tipo.items() if d["precision"] is not None and d["aristas_en_el_grafo"]}
    total = sum(d["aristas_en_el_grafo"] for d in con_dato.values())
    ponderada = (round(sum(d["precision"] * d["aristas_en_el_grafo"] for d in con_dato.values()) / total, 3)
                 if total else None)
    return {"por_tipo": por_tipo, "precision_ponderada": ponderada,
            "aristas_correctas_estimadas": round(ponderada * sum(tamanos.values())) if ponderada else None,
            "aristas_en_el_grafo": sum(tamanos.values()), "sin_etiqueta": sin_etiqueta}


def main() -> None:
    ap = argparse.ArgumentParser(description="F2: precisión de las interacciones del grafo.")
    ap.add_argument("accion", choices=("muestra", "calcular"))
    ap.add_argument("--planilla", default=str(PLANILLA))
    ap.add_argument("--db", default=str(GRAPH_DB_PATH))
    ap.add_argument("--forzar", action="store_true", help="pisar una planilla existente (se pierden etiquetas)")
    a = ap.parse_args()
    ruta = Path(a.planilla)
    if a.accion == "muestra":
        if ruta.exists() and not a.forzar:
            raise SystemExit(f"{ruta} ya existe (puede tener etiquetas). Usá --forzar para rehacerla.")
        filas, tamanos = armar_muestra(a.db)
        escribir_planilla(filas, ruta)
        print(f"{len(filas)} aristas en {ruta} (en el grafo: {tamanos}). Instrucciones: docs/ETIQUETADO_F2.md")
        return
    if not ruta.exists():
        raise SystemExit(f"No existe {ruta}: primero `muestra`.")
    _, tamanos = armar_muestra(a.db, cuotas={})
    informe = calcular(leer_planilla(ruta), tamanos)
    imprimir("Precisión de las interacciones (F2)", informe)
    if informe["sin_etiqueta"]:
        print(f"\nOjo: {len(informe['sin_etiqueta'])} filas sin etiqueta válida (si/no/duda): {informe['sin_etiqueta'][:20]}")
    print(f"\nInforme: {guardar('precision_grafo', informe)}")


if __name__ == "__main__":
    main()
