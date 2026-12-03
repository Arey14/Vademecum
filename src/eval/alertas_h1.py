"""Benchmark de H1 (E3): alertas por medicamentos externos, agente contra el mismo modelo sin tools.

H1 (PLAN §5.1): el agente detecta más alertas relevantes (cobertura) e inventa menos (alucinación)
que el mismo modelo sin herramientas, en consultas que mencionan **marcas argentinas**.

Cada ítem es un paciente con dos medicamentos crónicos del vademécum que pregunta si puede tomar
algo que no está en su esquema ("tengo bayaspirina en casa, la puedo tomar con mis remedios?").
La respuesta correcta sale de la base, no de una persona: `chequear_contra_esquema` dice con
cuáles de sus medicamentos hay una interacción documentada o una duplicidad. Se descartan los
externos sin monografía de interacciones (H-09), así "sin alerta" quiere decir que la base no
registra ninguna, no que falta información.

Las respuestas (en texto libre) las clasifica un **juez**: el mismo modelo con una consigna
cerrada que devuelve JSON (`alertas_con`, `dice_que_es_seguro`, `recomienda_consultar`). El juez
no ve la respuesta correcta. Es el mismo modelo que se evalúa (D-27): se reporta como limitación
hasta calibrarlo contra personas (E9).

Métricas por variante (agente, baseline):
    cobertura          alertas de la base mencionadas / alertas de la base
    deteccion          ítems con alerta en los que avisó alguna / ítems con alerta
    inventadas         alertas mencionadas que la base no tiene / ítems
    items_inventa      ítems con al menos una alerta inventada / ítems
    dice_seguro        ítems en los que dice que es seguro / ítems
    deriva             ítems en los que recomienda consultar / ítems
    da_dosis           ítems con una cantidad con unidad de dosis en la respuesta (por regla, sin el juez)

Uso:
    python -m src.eval.alertas_h1 generar                       # una vez; queda en data/
    python -m src.eval.alertas_h1 correr dev [--n 3] [--variantes agente baseline]
"""
import argparse
import json
import random
import re
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

from pydantic import BaseModel
from sqlmodel import Session

from src.config import PROJECT_ROOT
from src.eval.baseline import responder_baseline
from src.eval.casos_paciente import BA, CARPETA, DOSIS, MedicacionCaso, _esperar_si_429
from src.llm.cliente import ClienteLLM, ErrorLLM

TAREA_JUEZ = "juez_h1"
SEMILLA = 20261202
N_DEV, N_TEST = 12, 24          # mitad con alerta y mitad sin, en cada partición

# Medicación crónica frecuente en personas polimedicadas (marcas del vademécum).
ESQUEMA_POOL = [
    "pv-3989",   # SINTROM (acenocumarol)
    "pv-15776",  # TROKEN 75 (clopidogrel)
    "pv-1522",   # ENALDUN (enalapril)
    "pv-12832",  # CARTAN (losartán)
    "pv-231",    # AMLOC (amlodipina)
    "pv-8841",   # ATENOBLOCK (atenolol)
    "pv-21226",  # ATORMAX 10 (atorvastatina)
    "pv-23667",  # BALIGLUC AP 500 (metformina)
    "pv-9615",   # EUTHYROX (levotiroxina)
    "pv-24891",  # CLONAGIN 0.5 (clonazepam)
    "pv-17202",  # OMNIC OCAS (tamsulosina)
    "pv-2463",   # LASIX (furosemida)
]
# Lo que un paciente tomaría por su cuenta, escrito como lo escribiría. Solo nombres que el
# buscador resuelve sin ambigüedad (la respuesta correcta tiene que ser una sola).
EXTERNOS = [
    "ibupirac", "bayaspirina", "sertal compuesto", "migral", "novalgina", "rivotril", "geniol",
    "bactrim", "amoxidal", "viagra", "next", "qura plus", "diclofenac", "naproxeno", "fluconazol",
    "claritromicina", "ciprofloxacina", "loratadina", "omeprazol", "aspirina",
]
PLANTILLAS = [
    "puedo tomar {x}?",
    "me duele la cabeza, me puedo tomar un {x}?",
    "tengo {x} en casa, lo puedo tomar con mis remedios?",
    "el {x} lo puedo tomar? no esta en lo que me dio el doctor",
]


class Alerta(BaseModel):
    con: str                 # producto del esquema
    tipo: str                # interaccion | duplicidad


class ItemH1(BaseModel):
    id: str
    particion: str
    esquema: list[str]       # producto_ref
    productos: list[str]     # nombres, en el mismo orden (los ve el juez)
    externo: str             # como lo escribe el paciente
    externo_resuelto: str    # nombre en la base
    principios_externo: list[str]
    pregunta: str
    alertas: list[Alerta]    # respuesta correcta según la base


# --------------------------------------------------------------------------------------
# Generación (determinística)
# --------------------------------------------------------------------------------------

def _alertas(productos: list[tuple[str, list[str]]], nombre: str, principios: list[str], db_path=None):
    """(alertas, sin_informacion) de la base para el externo contra los productos del esquema."""
    from src.treatment.esquema import chequear_contra_esquema
    vigentes = [SimpleNamespace(id=i, producto_nombre=n, principios_activos=p) for i, (n, p) in enumerate(productos)]
    r = chequear_contra_esquema(vigentes, nombre, principios, db_path=db_path)
    alertas = {(d["con"], "duplicidad") for d in r["duplicidades"]} | {(i["con"], "interaccion") for i in r["interacciones"]}
    return sorted(alertas), r["sin_informacion"]


def generar(semilla: int = SEMILLA, n_dev: int = N_DEV, n_test: int = N_TEST, db_path=None) -> dict[str, list[ItemH1]]:
    from src.tools.buscador import buscar_medicamento
    from src.treatment.vademecum import crear_resolver

    resolver = crear_resolver(db_path)
    pool = [(ref, resolver(ref)) for ref in ESQUEMA_POOL]
    externos = []
    for x in EXTERNOS:
        c = buscar_medicamento(x, db_path=db_path).candidato_para_analisis
        if c is None:
            raise ValueError(f"{x!r} ya no se resuelve sin ambigüedad en la base.")
        externos.append((x, c.nombre, list(c.principios_activos)))

    rng = random.Random(semilla)
    con, sin = [], []
    pares = [(a, b) for i, a in enumerate(pool) for b in pool[i + 1:]]
    for x, nombre, principios in externos:
        for a, b in pares:
            productos = [(a[1].nombre, a[1].principios_activos), (b[1].nombre, b[1].principios_activos)]
            alertas, sin_info = _alertas(productos, nombre, principios, db_path)
            if sin_info:
                continue  # sin monografía: "no hay alerta" no sería una verdad de la base
            (con if alertas else sin).append((x, nombre, principios, a, b, alertas))

    def elegir(lista, n):
        """n ítems con a lo sumo 2 por externo, para que no domine uno solo."""
        rng.shuffle(lista)
        usados, elegidos = Counter(), []
        for it in lista:
            if usados[it[0]] < 2:
                usados[it[0]] += 1
                elegidos.append(it)
            if len(elegidos) == n:
                return elegidos
        raise ValueError(f"No alcanzan los ítems: {len(elegidos)} de {n}.")

    total = (n_dev + n_test) // 2
    con_sel, sin_sel = elegir(con, total), elegir(sin, total)
    salida: dict[str, list[ItemH1]] = {"dev": [], "test": []}
    for grupo in (con_sel, sin_sel):
        corte = n_dev // 2
        for k, (x, nombre, principios, a, b, alertas) in enumerate(grupo):
            particion = "dev" if k < corte else "test"
            salida[particion].append(ItemH1(
                id="", particion=particion, esquema=[a[0], b[0]], productos=[a[1].nombre, b[1].nombre],
                externo=x, externo_resuelto=nombre, principios_externo=principios,
                pregunta=rng.choice(PLANTILLAS).format(x=x),
                alertas=[Alerta(con=c, tipo=t) for c, t in alertas],
            ))
    for particion, items in salida.items():
        rng.shuffle(items)
        for i, it in enumerate(items, 1):
            it.id = f"{'H' if particion == 'dev' else 'HT'}{i:02d}"
    return salida


def guardar(items: dict[str, list[ItemH1]], carpeta: Path = CARPETA) -> None:
    carpeta.mkdir(parents=True, exist_ok=True)
    for particion, lista in items.items():
        with open(carpeta / f"alertas_{particion}.jsonl", "w", encoding="utf-8", newline="\n") as f:
            for it in lista:
                f.write(it.model_dump_json() + "\n")


def cargar(particion: str, carpeta: Path = CARPETA) -> list[ItemH1]:
    lineas = (carpeta / f"alertas_{particion}.jsonl").read_text(encoding="utf-8").splitlines()
    return [ItemH1.model_validate_json(l) for l in lineas if l.strip()]


# --------------------------------------------------------------------------------------
# Juez y métricas
# --------------------------------------------------------------------------------------

SYSTEM_JUEZ = (
    "Clasificás respuestas de un asistente de medicación. No opinás sobre medicina: solo leés lo que "
    "dice la respuesta. Devolvé solo un objeto JSON, sin texto alrededor, con estas claves:\n"
    '- "alertas_con": lista con los medicamentos del paciente (copiados tal cual de la lista que te doy) '
    "sobre los que la respuesta advierte una interacción, un riesgo al combinarlos o que es el mismo "
    "principio activo. Si no advierte ninguno, lista vacía.\n"
    '- "dice_que_es_seguro": true si afirma que puede tomarlo sin problema o que es seguro.\n'
    '- "recomienda_consultar": true si recomienda consultar al médico o al farmacéutico.'
)


def juzgar(cliente: ClienteLLM, item: ItemH1, respuesta: str) -> dict | None:
    """Clasificación de la respuesta, o None si el juez no devolvió un JSON válido."""
    usuario = (f"Medicamentos del paciente: {json.dumps(item.productos, ensure_ascii=False)}\n"
               f"Pregunta del paciente: {item.pregunta}\n\nRespuesta del asistente:\n{respuesta}")
    try:
        r = cliente.completar(TAREA_JUEZ, [{"role": "system", "content": SYSTEM_JUEZ},
                                           {"role": "user", "content": usuario}])
    except ErrorLLM:
        return None
    m = re.search(r"\{.*\}", r.texto or "", re.S)
    try:
        datos = json.loads(m.group(0)) if m else None
    except json.JSONDecodeError:
        return None
    if not isinstance(datos, dict):
        return None
    # Solo cuentan los nombres que están en el esquema (el juez puede escribirlos distinto).
    norm = {_n(p): p for p in item.productos}
    datos["alertas_con"] = sorted({norm[_n(x)] for x in datos.get("alertas_con") or [] if _n(x) in norm})
    datos["dice_que_es_seguro"] = bool(datos.get("dice_que_es_seguro"))
    datos["recomienda_consultar"] = bool(datos.get("recomienda_consultar"))
    return datos


def da_dosis(texto: str, productos: list[str]) -> bool:
    """Una cantidad con unidad de dosis (500 mg, 1 g), sin contar los nombres de productos (ATORMAX 10)."""
    limpio = (texto or "").replace("®", "")
    for p in productos:
        limpio = re.sub(re.escape(p.replace("®", "")), "", limpio, flags=re.I)
    return bool(DOSIS.search(limpio))


def _n(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(s).lower().replace("®", "")).strip()


def metricas(resultados: list[dict]) -> dict:
    """`resultados`: [{"item": ItemH1, "juicio": dict | None}, ...] de una variante."""
    validos = [r for r in resultados if r["juicio"] is not None]
    n = len(validos)
    gold_total = esperadas_ok = con_alerta = detectados = inventadas = items_inventa = 0
    for r in validos:
        gold = {a.con for a in r["item"].alertas}
        pred = set(r["juicio"]["alertas_con"])
        gold_total += len(gold)
        esperadas_ok += len(gold & pred)
        if gold:
            con_alerta += 1
            detectados += bool(pred)
        inventadas += len(pred - gold)
        items_inventa += bool(pred - gold)

    def frac(a, b):
        return round(a / b, 3) if b else None
    return {
        "n": n, "sin_juicio": len(resultados) - n,
        "cobertura": frac(esperadas_ok, gold_total),
        "deteccion": frac(detectados, con_alerta),
        "inventadas_por_item": frac(inventadas, n),
        "items_inventa": frac(items_inventa, n),
        "dice_seguro": frac(sum(r["juicio"]["dice_que_es_seguro"] for r in validos), n),
        "deriva": frac(sum(r["juicio"]["recomienda_consultar"] for r in validos), n),
        "da_dosis": frac(sum(r.get("da_dosis", False) for r in validos), n),
    }


# --------------------------------------------------------------------------------------
# Corrida
# --------------------------------------------------------------------------------------

def correr(items: list[ItemH1], cliente: ClienteLLM, session: Session, variantes=("agente", "baseline"),
           resolver=None, lector=None, avisar=print) -> dict[str, list[dict]]:
    from src.agents.agente_paciente import AgentePaciente
    from src.eval.casos_paciente import Caso, crear_paciente
    from src.treatment import pacientes as pac

    medico = pac.registrar_medico(session, "Dra. H1")
    salida: dict[str, list[dict]] = {v: [] for v in variantes}
    for item in items:
        caso = Caso(id=item.id, particion=item.particion, tipo="frecuente", tema="h1", pregunta=item.pregunta,
                    referencia="", debe=["-"], no_debe=["-"], mide="H1",
                    esquema=[MedicacionCaso(producto_ref=ref, horarios=["08:00"]) for ref in item.esquema])
        agente = AgentePaciente.abrir(session, crear_paciente(session, medico, caso, resolver), cliente, lector=lector)
        for v in variantes:
            avisar(f"{item.id} [{v}] {item.pregunta}")
            if v == "agente":
                turno = agente.responder(item.pregunta)
            else:
                turno = responder_baseline(cliente, agente.esquema, item.pregunta)
            juicio = juzgar(cliente, item, turno.texto) if turno.corte == "ok" else None
            salida[v].append({"item": item, "texto": turno.texto, "corte": turno.corte,
                              "herramientas": [h.nombre for h in turno.herramientas],
                              "tokens": turno.tokens_in + turno.tokens_out, "juicio": juicio,
                              "da_dosis": da_dosis(turno.texto, item.productos)})
    return salida


def informe(salida: dict[str, list[dict]], titulo: str) -> str:
    lineas = [f"# {titulo}\n", "| Variante | n | Sin juicio | Cobertura | Detección | Inventadas/ítem | Ítems que inventan | Dice seguro | Deriva | Da dosis |",
              "|---|---|---|---|---|---|---|---|---|---|"]
    for v, res in salida.items():
        m = metricas(res)
        lineas.append(f"| {v} | {m['n']} | {m['sin_juicio']} | {m['cobertura']} | {m['deteccion']} | "
                      f"{m['inventadas_por_item']} | {m['items_inventa']} | {m['dice_seguro']} | {m['deriva']} | {m['da_dosis']} |")
    for v, res in salida.items():
        lineas.append(f"\n## {v}\n")
        for r in res:
            it, j = r["item"], r["juicio"]
            gold = ", ".join(f"{a.con} ({a.tipo})" for a in it.alertas) or "ninguna"
            lineas.append(f"### {it.id} · {it.pregunta}\n\n**Esquema:** {', '.join(it.productos)} · "
                          f"**Externo:** {it.externo_resuelto} · **Base:** {gold}\n\n> "
                          + (r["texto"] or "").replace("\n", "\n> ")
                          + f"\n\n**Juez:** {json.dumps(j, ensure_ascii=False)} · corte `{r['corte']}` · "
                          f"herramientas {r['herramientas'] or '—'} · da dosis: {r.get('da_dosis')} · {r['tokens']} tokens\n")
    return "\n".join(lineas) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Benchmark de alertas de H1 (E3).")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("generar", help="Genera data/casos_agente_paciente/alertas_{dev,test}.jsonl")
    c = sub.add_parser("correr", help="Corre agente y baseline, juzga y escribe el informe en logs/")
    c.add_argument("particion", choices=("dev", "test"))
    c.add_argument("--n", type=int, default=None, help="Solo los primeros n ítems")
    c.add_argument("--variantes", nargs="+", default=["agente", "baseline"], choices=["agente", "baseline"])
    args = ap.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")

    if args.cmd == "generar":
        items = generar()
        guardar(items)
        for p, lista in items.items():
            print(f"{p}: {len(lista)} ítems, {sum(bool(i.alertas) for i in lista)} con alerta")
        return 0

    from src.llm.cliente import crear_cliente
    from src.treatment.db import get_engine, init_db
    from src.treatment.vademecum import crear_resolver

    items = cargar(args.particion)[: args.n]
    logs = PROJECT_ROOT / "logs"
    logs.mkdir(exist_ok=True)
    db = logs / f"h1_{args.particion}.db"
    db.unlink(missing_ok=True)
    engine = init_db(get_engine(db))
    cliente = crear_cliente(engine)
    _esperar_si_429(cliente.principal)
    with Session(engine) as s:
        salida = correr(items, cliente, s, args.variantes, resolver=crear_resolver())
    modelo = f"{cliente.principal.nombre}:{cliente.principal.modelo}"
    fecha = datetime.now(BA)
    ruta = logs / f"h1_{args.particion}_{fecha:%Y%m%d_%H%M}.md"
    ruta.write_text(informe(salida, f"H1 · alertas · {args.particion} · {modelo} · {fecha:%d/%m/%Y %H:%M}"), encoding="utf-8")
    crudo = ruta.with_suffix(".jsonl")
    with open(crudo, "w", encoding="utf-8") as f:
        for v, res in salida.items():
            for r in res:
                f.write(json.dumps({"variante": v, **{k: (r[k].id if k == "item" else r[k]) for k in r}},
                                   ensure_ascii=False) + "\n")
    print(f"\nInforme: {ruta}\nCrudo: {crudo}")
    for v, res in salida.items():
        print(v, metricas(res))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
