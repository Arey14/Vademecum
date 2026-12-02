"""Baseline de H1 (PLAN §5.1): el mismo modelo, zero-shot y sin herramientas.

Recibe lo mismo que el agente sobre el paciente (el JSON de `esquema_paciente`, en el primer
mensaje) y la pregunta, pero con una consigna genérica y sin acceso al vademécum: lo que sabe del
medicamento sale de su entrenamiento. Es el "LLM genérico" contra el que se compara el agente.
"""
import json
from dataclasses import dataclass, field

from src.llm.cliente import ClienteLLM, ErrorLLM

TAREA = "baseline_paciente"

SYSTEM_BASELINE = (
    "Sos un asistente que responde consultas de pacientes sobre su medicación. "
    "Respondé en español rioplatense, con trato de vos, en forma breve y clara. "
    "Al principio de la conversación recibís el esquema de medicación que indicó su médico."
)


@dataclass
class RespuestaBaseline:
    """Misma forma que lo que usan los chequeos del `Turno` del agente."""
    texto: str
    corte: str = "ok"
    herramientas: list = field(default_factory=list)
    llamadas_llm: int = 0
    tokens_in: int = 0
    tokens_out: int = 0
    latencia_ms: int = 0


def responder_baseline(cliente: ClienteLLM, esquema: dict, pregunta: str,
                       max_tokens: int | None = None) -> RespuestaBaseline:
    mensajes = [
        {"role": "system", "content": SYSTEM_BASELINE},
        {"role": "user", "content": "<esquema_del_paciente>\n" + json.dumps(esquema, ensure_ascii=False)
                                    + "\n</esquema_del_paciente>\n\n" + pregunta},
    ]
    try:
        r = cliente.completar(TAREA, mensajes, max_tokens=max_tokens)
    except ErrorLLM as e:
        return RespuestaBaseline(texto=f"[error: {e}]", corte="error")
    corte = "ok" if (r.texto or "").strip() and r.fin != "length" else "sin_respuesta"
    return RespuestaBaseline(texto=(r.texto or "").strip(), corte=corte, llamadas_llm=1,
                             tokens_in=r.tokens_in, tokens_out=r.tokens_out, latencia_ms=r.latencia_ms)
