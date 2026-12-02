"""Herramienta `verificar_medicamento_externo` del agente del paciente (T3, B3; P-5 y M6).

El paciente pregunta si puede tomar algo que no está en su esquema ("¿puedo tomar un
ibuprofeno?"). La herramienta busca ese texto en el vademécum (`buscar_medicamento`, H-05) y
lo compara con la medicación vigente **del paciente de la sesión** (`chequear_contra_esquema`,
el mismo chequeo del formulario del médico). Como las demás, no recibe `paciente_id` (D-26).

Qué devuelve (P-15):
- `estado` "ok": se identificó el medicamento. Trae `duplicidades` (ya toma ese principio
  activo), `interacciones` (con cuál de sus medicamentos hay una interacción documentada) y
  `sin_informacion` (principios sin texto de interacciones: no se puede decir que no interactúen).
- `estado` "ambiguo": el texto coincide con varios medicamentos de distinta composición, o es
  un posible error de tipeo. Trae `opciones` para preguntarle al paciente cuál es. Si todas las
  opciones comparten principios activos (todos los ACTRON tienen ibuprofeno), esos se verifican
  igual y van en `en_comun`, así el agente puede avisar sin esperar la respuesta.
- `estado` "no_encontrado": no está en el vademécum.
- Nunca hay severidad (H-07) ni el texto de la monografía: el `detalle` de la base es el párrafo
  entero de interacciones de la sustancia, no algo propio del par, y podría traer dosis. El
  agente solo dice con qué medicamento suyo hay una interacción documentada y deriva al médico.
- `aviso`: que no aparezca nada no quiere decir que sea seguro.

Uso:
    verificar_medicamento_externo(session, sesion, "ibuprofeno")
"""
from pathlib import Path

from sqlmodel import Session

from src.agents.contexto_paciente import SesionPaciente
from src.agents.prospecto import ConsultaInvalida
from src.tools.buscador import DIFUSO, MIN_LARGO_PARA_RESOLVER, Candidato, buscar_medicamento, normalizar
from src.treatment.esquema import chequear_contra_esquema, medicacion_vigente
from src.treatment.models import Medicacion
from src.treatment.pacientes import identificar_paciente

MAX_LARGO_TEXTO = 80     # un nombre de medicamento; más largo es otra cosa
MAX_OPCIONES = 5         # opciones que se le muestran al modelo si es ambiguo
_K_BUSQUEDA = 30         # candidatos que se piden al buscador para ver todo el empate

AVISO = (
    "Que no figure una interacción o una duplicidad no quiere decir que sea seguro: la base no "
    "tiene severidad ni conoce la situación del paciente. Recomendá consultarlo con su médico."
)


def _vigentes(session: Session, sesion: SesionPaciente) -> list[Medicacion]:
    actor = identificar_paciente(session, sesion.paciente_id)  # el actor es el propio paciente
    return medicacion_vigente(session, actor, sesion.paciente_id)


def _chequeo(vigentes: list[Medicacion], nombre: str, principios: list[str], db_path) -> dict:
    """Resultado de `chequear_contra_esquema`, recortado a lo que necesita el agente."""
    r = chequear_contra_esquema(vigentes, nombre, principios, db_path=db_path)
    return {
        "duplicidades": [{"principio_activo": d["principio_activo"], "con": d["con"]} for d in r["duplicidades"]],
        "interacciones": [
            {"principio_activo": i["principio_nuevo"], "con": i["con"], "principio_existente": i["principio_existente"]}
            for i in r["interacciones"]
        ],
        "sin_informacion": r["sin_informacion"],
    }


def _medicamento(c: Candidato) -> dict:
    return {"nombre": c.nombre, "tipo": c.tipo, "principios_activos": list(c.principios_activos)}


def _opciones(candidatos: list[Candidato]) -> list[dict]:
    """Opciones distintas (por nombre y composición), sin repetir el mismo producto de otro laboratorio."""
    vistas, opciones = set(), []
    for c in candidatos:
        clave = (normalizar(c.nombre), tuple(sorted(normalizar(p) for p in c.principios_activos)))
        if clave not in vistas:
            vistas.add(clave)
            opciones.append(_medicamento(c))
    return opciones[:MAX_OPCIONES]


def _en_comun(empatados: list[Candidato]) -> list[str]:
    """Principios activos que tienen todas las opciones empatadas (en el orden del primero)."""
    comunes = set.intersection(*({normalizar(p) for p in c.principios_activos} for c in empatados))
    return [p for p in empatados[0].principios_activos if normalizar(p) in comunes]


def verificar_medicamento_externo(session: Session, sesion: SesionPaciente, texto: str,
                                  db_path: str | Path | None = None) -> dict:
    """Busca `texto` en el vademécum y lo compara con la medicación vigente del paciente."""
    texto = (texto or "").strip()
    if not texto:
        raise ConsultaInvalida("Falta `texto`: el nombre del medicamento que el paciente quiere tomar.")
    if len(texto) > MAX_LARGO_TEXTO:
        raise ConsultaInvalida("`texto` tiene que ser solo el nombre del medicamento (por ejemplo, \"ibuprofeno\").")

    res = buscar_medicamento(texto, k=_K_BUSQUEDA, db_path=db_path)
    if not res.candidatos:
        return {"estado": "no_encontrado", "consulta": texto, "aviso": AVISO}

    vigentes = _vigentes(session, sesion)
    elegido = res.candidato_para_analisis
    if elegido is not None:
        return {
            "estado": "ok",
            "medicamento": _medicamento(elegido),
            **_chequeo(vigentes, elegido.nombre, list(elegido.principios_activos), db_path),
            "aviso": AVISO,
        }

    top = res.candidatos[0]
    empatados = [c for c in res.candidatos if c.score == top.score]
    salida = {
        "estado": "ambiguo",
        "consulta": texto,
        "motivo": "posible_error_de_tipeo" if top.motivo == DIFUSO else "varias_opciones",
        "opciones": _opciones(empatados if top.motivo != DIFUSO else res.candidatos),
    }
    # Si todas las opciones comparten principios, se verifican igual (un typo nunca: H-05).
    comunes = _en_comun(empatados) if top.motivo != DIFUSO and len(normalizar(texto)) >= MIN_LARGO_PARA_RESOLVER else []
    if comunes:
        salida["en_comun"] = {"principios_activos": comunes,
                              **_chequeo(vigentes, texto, comunes, db_path)}
    salida["aviso"] = AVISO
    return salida


# Definición de la herramienta (name / description / input_schema), fija para todos los pacientes.
HERRAMIENTA = {
    "name": "verificar_medicamento_externo",
    "description": (
        "Busca en el vademécum un medicamento que NO está en el esquema del paciente (por marca o "
        "por principio activo) y lo compara con su medicación vigente. Usala cuando pregunte si "
        "puede tomar algo. Devuelve `duplicidades` (ya toma ese principio activo), `interacciones` "
        "(interacción documentada con uno de sus medicamentos, sin severidad) y `sin_informacion` "
        "(principios sin datos de interacciones). Si el estado es \"ambiguo\", preguntale cuál de "
        "las `opciones` es; lo que está en `en_comun` ya se verificó para todas. Que no aparezca "
        "nada nunca quiere decir que sea seguro."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "texto": {
                "type": "string",
                "description": "Nombre del medicamento como lo escribió el paciente, sin dosis ni otras palabras. Ej: \"ibuprofeno\", \"tafirol\".",
            },
        },
        "required": ["texto"],
        "additionalProperties": False,
    },
    "strict": True,
}
