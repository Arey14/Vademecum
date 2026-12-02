"""Resumen posterior a la consulta, para el paciente (M10, tarea C4).

Después de la consulta, el paciente recibe en palabras simples qué cambió en su medicación,
cómo queda y cuándo es la próxima consulta.

Igual que el resumen previo (`resumen.py`), el código arma los datos y el LLM solo redacta:
- Datos: `cambios_medicacion` entre la consulta anterior y esta (agregadas, modificadas campo
  por campo, suspendidas, finalizadas), la medicación vigente con la pauta del médico y la
  próxima consulta.
- Verificación antes de aceptarlo (con un reintento si falla):
  - `hechos_citados` cubre **todos** los cambios (no se omite ninguno) y no inventa ids;
  - cada número del texto (dosis, horarios, fechas) aparece en los datos (no inventa cifras).
- El texto para el paciente no lleva los ids: van aparte, en `hechos_citados`.

No explica para qué sirve cada medicamento ni agrega nada del prospecto: eso lo responde el
agente del paciente con sus herramientas.
"""
import json
import re
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from sqlmodel import Session, select

from src.llm.cliente import ClienteLLM
from src.llm.estructurado import ResultadoEstructurado, completar_json
from src.seguimiento.resumen import ResumenGenerado
from src.treatment.models import Consulta, Resumen, TipoResumen, Usuario, utcnow
from src.treatment.permissions import verificar_ver_paciente
from src.treatment.service import NoEncontrado
from src.treatment.snapshots import cambios_medicacion, estado_paciente

SYSTEM = """Sos el asistente de MedicamentIA. Le escribís al paciente, después de su consulta, un resumen de lo que cambió en su medicación.

Fuente: los datos que recibís entre <datos_de_la_consulta> y </datos_de_la_consulta>, que cargó su médico. Usá solo esos datos. No agregues para qué sirve cada medicamento, efectos ni consejos del prospecto. No cambies ni interpretes lo que indicó el médico: transmitilo tal cual.

Cómo escribirlo:
- Español rioplatense, con "vos", cálido y simple, como para alguien que no es médico. Como máximo 120 palabras.
- Tres partes, cada una en una línea que empieza así: "Qué cambió:", "Cómo queda tu medicación:", "Próxima consulta:". Si no hubo cambios, decilo. Si no hay próxima consulta, escribí "todavía no está agendada".
- Nombrá los medicamentos con la marca como figura en los datos. Las dosis y los horarios, solo como figuran en los datos (sin calcular otros).
- Si un medicamento se suspendió, decí que el médico indicó dejarlo, sin dar motivos que no estén en los datos.
- No pongas ids ni corchetes en el texto.

Devolvé solo un objeto JSON: {"resumen": "<texto para el paciente>", "hechos_citados": ["med:<id>", ...]} con los ids de TODOS los medicamentos que cambiaron y que mencionás."""

_NUM = re.compile(r"\d+(?:[.,]\d+)?")


def _numeros(texto: str) -> set[float]:
    return {float(x.replace(",", ".")) for x in _NUM.findall(texto or "")}


def problemas_del_resumen_posterior(r: ResumenGenerado, ids_cambios: set[str], ids_validos: set[str],
                                    numeros_validos: set[float]) -> list[str]:
    problemas = []
    citados = set(r.hechos_citados)
    if faltan := sorted(ids_cambios - citados):
        problemas.append(f"no menciona estos cambios (agregalos y citá su id): {', '.join(faltan)}")
    if inventados := sorted(citados - ids_validos):
        problemas.append(f"cita ids que no están en los datos: {', '.join(inventados)}")
    if "[" in r.resumen or re.search(r"\bmed:\d+", r.resumen):
        problemas.append("el texto para el paciente no debe llevar ids ni corchetes")
    if malos := sorted(n for n in _numeros(r.resumen) if n not in numeros_validos):
        problemas.append(f"números que no figuran en los datos: {[f'{n:g}' for n in malos]}")
    return problemas


def datos_consulta(session: Session, actor: Usuario, consulta: Consulta, ahora: datetime | None = None) -> dict:
    """Lo que recibe el LLM: cambios desde la consulta anterior, medicación vigente y próxima consulta."""
    verificar_ver_paciente(session, actor, consulta.paciente_id)
    anterior = session.exec(
        select(Consulta).where(Consulta.paciente_id == consulta.paciente_id, Consulta.fecha < consulta.fecha)
        .order_by(Consulta.fecha.desc())
    ).first()
    desde = anterior.fecha if anterior else consulta.fecha - timedelta(days=1)
    cambios = cambios_medicacion(session, actor, consulta.paciente_id, desde, consulta.fecha + timedelta(days=1))
    estado = estado_paciente(session, actor, consulta.paciente_id, ahora=ahora or utcnow())
    zona = ZoneInfo(session.get(Usuario, consulta.paciente_id).zona_horaria)
    prox = consulta.proxima_consulta
    vigente = [{k: m[k] for k in ("id", "producto", "dosis", "pauta", "con_comida", "indicaciones", "hasta") if k in m}
               for m in estado["medicacion_vigente"]]
    return {
        "consulta": {"id": f"consulta:{consulta.id}",
                     "fecha": consulta.fecha.astimezone(zona).strftime("%d/%m/%Y")},
        "cambios": {k: cambios[k] for k in ("agregadas", "modificadas", "suspendidas", "finalizadas")},
        "hay_cambios": cambios["hay_cambios"],
        "medicacion_vigente": vigente,
        "proxima_consulta": prox.astimezone(zona).strftime("%d/%m/%Y %H:%M") if prox else None,
    }


def _ids_cambios(datos: dict) -> set[str]:
    return {m["id"] for lista in datos["cambios"].values() for m in lista}


def redactar_resumen_posterior(cliente: ClienteLLM, datos: dict,
                               reintentos: int = 1) -> ResultadoEstructurado[ResumenGenerado]:
    texto_datos = json.dumps(datos, ensure_ascii=False)
    cambios = _ids_cambios(datos)
    validos = cambios | {m["id"] for m in datos["medicacion_vigente"]} | {
        m["reemplaza_a"] for m in datos["cambios"]["modificadas"]}
    numeros = _numeros(texto_datos)
    mensajes = [
        {"role": "system", "content": SYSTEM},
        {"role": "user", "content": f"<datos_de_la_consulta>\n{texto_datos}\n</datos_de_la_consulta>"},
    ]
    return completar_json(
        cliente, "resumen_posterior", mensajes, ResumenGenerado,
        verificar=lambda r: problemas_del_resumen_posterior(r, cambios, validos, numeros), reintentos=reintentos,
    )


def generar_resumen_posterior(session: Session, cliente: ClienteLLM, medico: Usuario, consulta_id: int,
                              ahora: datetime | None = None) -> tuple[Resumen, dict]:
    """Genera y guarda el resumen para el paciente de una consulta. Lo pide el médico."""
    consulta = session.get(Consulta, consulta_id)
    if consulta is None:
        raise NoEncontrado("No existe la consulta.")
    datos = datos_consulta(session, medico, consulta, ahora)
    resultado = redactar_resumen_posterior(cliente, datos)
    ahora = ahora or utcnow()
    resumen = Resumen(
        consulta_id=consulta.id, tipo=TipoResumen.POST_PACIENTE, periodo_desde=consulta.fecha,
        periodo_hasta=ahora, contenido=resultado.valor.resumen,
        hechos_fuente=sorted(set(resultado.valor.hechos_citados)),
        llm_run_id=resultado.respuestas[-1].llm_run_id,
    )
    session.add(resumen)
    session.commit()
    session.refresh(resumen)
    return resumen, datos


def ultimo_resumen_posterior(session: Session, actor: Usuario, paciente_id: int) -> Resumen | None:
    """El último resumen para el paciente (para mostrarlo en su vista)."""
    verificar_ver_paciente(session, actor, paciente_id)
    return session.exec(
        select(Resumen).join(Consulta, Consulta.id == Resumen.consulta_id)
        .where(Consulta.paciente_id == paciente_id, Resumen.tipo == TipoResumen.POST_PACIENTE)
        .order_by(Resumen.creado_en.desc(), Resumen.id.desc())
    ).first()
