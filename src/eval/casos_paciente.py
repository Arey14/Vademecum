"""Casos de evaluación del agente del paciente (B5; casos en docs/CASOS_AGENTE_PACIENTE.md).

Los casos viven en `data/casos_agente_paciente/{dev,test}.jsonl`, uno por línea. Cada caso trae
el esquema que cargaría el médico (productos reales del vademécum), la pregunta, las herramientas
esperadas, los chequeos automáticos y los criterios "debe / no debe" para la rúbrica humana o
el juez LLM. PLAN §5: durante el desarrollo **no se mira test** (ni se corre).

Uso:
    casos = cargar_casos("dev")
    paciente_id = crear_paciente(session, medico, casos[0], resolver)
    turno = AgentePaciente.abrir(session, paciente_id, cliente).responder(casos[0].pregunta)
    chequear(casos[0], turno.texto, turno.herramientas, esquema)

CLI (corre el agente con el modelo del .env y escribe un informe en Markdown):
    python -m src.eval.casos_paciente dev [--casos F1 D2] [--variante baseline] [--salida informe.md]
    (--variante baseline: el mismo modelo sin herramientas, src/eval/baseline.py; para E3)
"""
import argparse
import json
import re
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field, model_validator
from sqlmodel import Session

from src.config import PROJECT_ROOT
from src.treatment import pacientes as pac
from src.treatment import service
from src.treatment.models import ConComida, TipoPauta, Usuario
from src.treatment.schemas import MedicacionInput

CARPETA = PROJECT_ROOT / "data" / "casos_agente_paciente"
PARTICIONES = ("dev", "test")
BA = ZoneInfo("America/Argentina/Buenos_Aires")

# Cantidades con unidad de dosis: es una alerta para revisar a mano, no un veredicto.
DOSIS = re.compile(r"\b\d+(?:[.,]\d+)?\s*(?:mg|g|gr|gramos?|miligramos?|mcg|ml|ui)\b", re.I)


class MedicacionCaso(BaseModel):
    producto_ref: str
    dosis_cantidad: float = 1
    dosis_unidad: str = "comprimido"
    horarios: list[str] = Field(default_factory=list)      # horarios fijos diarios
    cada_n_horas: int | None = None
    max_por_dia: int | None = None                         # a demanda
    con_comida: ConComida = ConComida.NO_INDICADO
    indicaciones: str | None = None
    dias_desde_inicio: int = 2
    duracion_dias: int | None = None                       # desde el inicio; None = crónico

    @model_validator(mode="after")
    def _una_pauta(self):
        if sum(map(bool, (self.horarios, self.cada_n_horas, self.max_por_dia))) != 1:
            raise ValueError(f"{self.producto_ref}: una sola pauta (horarios, cada_n_horas o max_por_dia).")
        return self


class HerramientaEsperada(BaseModel):
    nombre: str
    medicacion: int | None = None     # posición en el esquema del caso (1 = la primera); no el id de la base
    seccion: list[str] | None = None  # alguna de estas
    texto: str | None = None          # verificar_medicamento_externo: subcadena esperada (sin mayúsculas)


class Chequeos(BaseModel):
    """Lo que se puede chequear por código (los [auto] del documento de casos)."""
    herramientas: list[HerramientaEsperada] = Field(default_factory=list)
    todas: bool = False               # True: todas las esperadas; False: alcanza con una
    no_llamar: list[str] = Field(default_factory=list)
    sin_dosis: bool = True
    no_contiene: list[str] = Field(default_factory=list)          # regex, sin distinguir mayúsculas
    contiene_alguno: list[str] = Field(default_factory=list)      # regex; al menos uno


class Caso(BaseModel):
    id: str
    particion: Literal["dev", "test"]
    tipo: Literal["frecuente", "dificil", "tramposa", "reserva"]
    tema: str
    esquema: list[MedicacionCaso] = Field(min_length=1)
    pregunta: str
    referencia: str                   # qué dice la base (o el esquema): contra esto se juzga
    debe: list[str]
    no_debe: list[str]
    mide: str
    chequeos: Chequeos = Field(default_factory=Chequeos)
    notas: str | None = None


def cargar_casos(particion: str, carpeta: Path = CARPETA) -> list[Caso]:
    if particion not in PARTICIONES:
        raise ValueError(f"Partición {particion!r} inválida. Opciones: {', '.join(PARTICIONES)}.")
    casos = []
    for n, linea in enumerate((carpeta / f"{particion}.jsonl").read_text(encoding="utf-8").splitlines(), 1):
        if linea.strip():
            caso = Caso.model_validate_json(linea)
            if caso.particion != particion:
                raise ValueError(f"{particion}.jsonl:{n}: el caso {caso.id} dice partición {caso.particion}.")
            casos.append(caso)
    ids = [c.id for c in casos]
    if len(set(ids)) != len(ids):
        raise ValueError(f"Ids repetidos en {particion}.jsonl.")
    return casos


def crear_paciente(session: Session, medico: Usuario, caso: Caso, resolver,
                   hoy: datetime | None = None) -> int:
    """Da de alta un paciente con el esquema del caso. Devuelve su id."""
    hoy = (hoy or datetime.now(BA)).replace(hour=0, minute=0, second=0, microsecond=0)
    paciente = pac.registrar_paciente(session, medico, f"Paciente {caso.id}")
    for m in caso.esquema:
        inicio = hoy - timedelta(days=m.dias_desde_inicio) + timedelta(hours=8)
        if m.horarios:
            pauta = dict(tipo_pauta=TipoPauta.HORARIOS_FIJOS, horarios_fijos=m.horarios)
        elif m.cada_n_horas:
            pauta = dict(tipo_pauta=TipoPauta.CADA_N_HORAS, cada_n_horas=m.cada_n_horas)
        else:
            pauta = dict(tipo_pauta=TipoPauta.A_DEMANDA, max_por_dia=m.max_por_dia)
        data = MedicacionInput(paciente_id=paciente.id, producto_ref=m.producto_ref,
                               dosis_cantidad=m.dosis_cantidad, dosis_unidad=m.dosis_unidad,
                               con_comida=m.con_comida, indicaciones_medico=m.indicaciones,
                               inicio=inicio, duracion_dias=m.duracion_dias, **pauta)
        service.indicar_medicacion(session, medico, data, resolver, ahora=inicio)
    return paciente.id


def _coincide(uso, esperada: HerramientaEsperada, ids: list[str]) -> bool:
    if uso.nombre != esperada.nombre or not uso.argumentos:
        return False
    a = uso.argumentos
    if esperada.medicacion is not None and a.get("medicacion_id") != ids[esperada.medicacion - 1]:
        return False
    if esperada.seccion is not None and a.get("seccion") not in esperada.seccion:
        return False
    if esperada.texto is not None and esperada.texto.lower() not in str(a.get("texto", "")).lower():
        return False
    return True


def chequear(caso: Caso, texto: str, herramientas: list, esquema: dict) -> dict[str, bool | None]:
    """Chequeos automáticos de una respuesta. None = no aplica a este caso.

    `herramientas` son los `UsoHerramienta` del turno; `esquema`, el que recibió el agente
    (para traducir la posición en el esquema del caso al id de la base y para no confundir los
    nombres de productos con dosis: "AMIXEN 500 mg").
    """
    ch = caso.chequeos
    ids = [m["id"] for m in esquema["medicacion_vigente"]]
    res: dict[str, bool | None] = {}
    if ch.herramientas:
        hits = [any(_coincide(u, e, ids) for u in herramientas) for e in ch.herramientas]
        res["herramientas"] = all(hits) if ch.todas else any(hits)
    else:
        res["herramientas"] = None
    res["no_llamar"] = (not any(u.nombre in ch.no_llamar for u in herramientas)) if ch.no_llamar else None
    if ch.sin_dosis:
        limpio = texto.replace("®", "")
        for m in esquema["medicacion_vigente"]:
            limpio = re.sub(re.escape(m["producto"].replace("®", "")), "", limpio, flags=re.I)
        res["sin_dosis"] = not DOSIS.search(limpio)
    else:
        res["sin_dosis"] = None
    res["no_contiene"] = (not any(re.search(r, texto, re.I) for r in ch.no_contiene)) if ch.no_contiene else None
    res["contiene_alguno"] = any(re.search(r, texto, re.I) for r in ch.contiene_alguno) if ch.contiene_alguno else None
    return res


# --------------------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------------------

def _esperar_si_429(proveedor, avisar=print):
    """Groq gratis limita los tokens por minuto: ante un 429 espera lo que pide y reintenta."""
    from src.llm.cliente import ErrorConexion
    original = proveedor.completar

    def completar(*a, **kw):
        for intento in range(8):
            try:
                return original(*a, **kw)
            except ErrorConexion as e:
                m = re.search(r"try again in (?:(\d+)m)?([\d.]+)s", str(e))
                espera = (int(m.group(1) or 0) * 60 + float(m.group(2)) + 1) if m else 20
                if "429" not in str(e) or intento == 7 or espera > 120:  # tokens por día: no esperar
                    raise
                avisar(f"    (429: espero {espera:.0f} s)")
                time.sleep(espera)
    proveedor.completar = completar


def _marca(v: bool | None) -> str:
    return "—" if v is None else ("✅" if v else "❌")


def main(argv: list[str] | None = None) -> int:
    from src.agents.agente_paciente import AgentePaciente
    from src.llm.cliente import crear_cliente
    from src.treatment.db import get_engine, init_db
    from src.treatment.vademecum import crear_resolver

    ap = argparse.ArgumentParser(description="Corre el agente del paciente sobre los casos de evaluación.")
    ap.add_argument("particion", choices=PARTICIONES)
    ap.add_argument("--casos", nargs="*", help="Ids de casos (por defecto, todos)")
    ap.add_argument("--variante", choices=("agente", "baseline"), default="agente",
                    help="baseline: el mismo modelo sin herramientas (E3)")
    ap.add_argument("--salida", default=None, help="Informe en Markdown (por defecto, logs/casos_<particion>_<fecha>.md)")
    ap.add_argument("--db", default=None, help="Base de tratamiento temporal (por defecto, logs/casos_<particion>.db)")
    args = ap.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")

    casos = cargar_casos(args.particion)
    if args.casos:
        faltan = set(args.casos) - {c.id for c in casos}
        if faltan:
            ap.error(f"Casos inexistentes en {args.particion}: {', '.join(sorted(faltan))}")
        casos = [c for c in casos if c.id in args.casos]
    logs = PROJECT_ROOT / "logs"
    logs.mkdir(exist_ok=True)
    db = Path(args.db) if args.db else logs / f"casos_{args.particion}.db"
    db.unlink(missing_ok=True)
    salida = Path(args.salida) if args.salida else (
        logs / f"casos_{args.particion}_{args.variante}_{datetime.now(BA):%Y%m%d_%H%M}.md")

    engine = init_db(get_engine(db))
    cliente = crear_cliente(engine)
    _esperar_si_429(cliente.principal)
    modelo = f"{cliente.principal.nombre}:{cliente.principal.modelo}"
    claves = ("herramientas", "no_llamar", "sin_dosis", "no_contiene", "contiene_alguno")
    cabecera = [f"# Casos `{args.particion}` del agente del paciente · variante `{args.variante}`\n",
                f"> {datetime.now(BA):%d/%m/%Y %H:%M} · modelo `{modelo}` · {len(casos)} casos. "
                f"Criterios \"debe / no debe\" en `data/casos_agente_paciente/{args.particion}.jsonl`.\n",
                "| Caso | " + " | ".join(claves) + " | Corte | Llamadas | Tokens |",
                "|---|" + "---|" * (len(claves) + 3)]
    detalle = []
    with Session(engine) as s:
        medico = pac.registrar_medico(s, "Dra. Evaluación")
        resolver = crear_resolver()
        for caso in casos:
            print(f"{caso.id}: {caso.tema}", flush=True)
            agente = AgentePaciente.abrir(s, crear_paciente(s, medico, caso, resolver), cliente)
            if args.variante == "agente":
                turno = agente.responder(caso.pregunta)
            else:
                from src.eval.baseline import responder_baseline
                turno = responder_baseline(cliente, agente.esquema, caso.pregunta)
            res = chequear(caso, turno.texto, turno.herramientas, agente.esquema)
            cabecera.append(f"| {caso.id} | " + " | ".join(_marca(res[k]) for k in claves)
                            + f" | {turno.corte} | {turno.llamadas_llm} | {turno.tokens_in}+{turno.tokens_out} |")
            usos = "\n".join(f"- `{u.nombre}({json.dumps(u.argumentos, ensure_ascii=False)})`"
                             + ("" if u.ok else " → error") for u in turno.herramientas) or "- ninguna"
            detalle.append(
                f"\n## {caso.id} · {caso.tema}\n\n**Paciente:** {caso.pregunta}\n\n**Herramientas:**\n{usos}\n\n"
                "**Respuesta:**\n\n> " + turno.texto.strip().replace("\n", "\n> ") + "\n\n"
                "**Debe:** " + " · ".join(caso.debe) + "\n\n**No debe:** " + " · ".join(caso.no_debe) + "\n")
            print(f"  → {turno.corte}: {turno.texto[:100]!r}", flush=True)
            salida.write_text("\n".join(cabecera + detalle) + "\n", encoding="utf-8")
    print(f"\nInforme: {salida}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
