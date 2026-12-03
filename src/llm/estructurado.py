"""Salida estructurada: pedir JSON, validarlo con Pydantic y reintentar si no cumple.

Es un loop de verificación contra un criterio automático: si la respuesta no es un JSON
válido para el schema (o no pasa una verificación extra del llamador), se le devuelve el
error al modelo y se reintenta hasta `reintentos` veces. Cada intento queda en `LlmRun`.
"""
import json
import re
from dataclasses import dataclass, field
from typing import Callable, Generic, TypeVar

from pydantic import BaseModel, ValidationError

from src.llm.cliente import ClienteLLM, Respuesta

M = TypeVar("M", bound=BaseModel)

_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)


class SalidaInvalida(Exception):
    """El modelo no devolvió una salida válida ni después de los reintentos."""

    def __init__(self, mensaje: str, respuestas: list[Respuesta]):
        super().__init__(mensaje)
        self.respuestas = respuestas


@dataclass
class ResultadoEstructurado(Generic[M]):
    valor: M
    respuestas: list[Respuesta] = field(default_factory=list)   # una por intento

    @property
    def intentos(self) -> int:
        return len(self.respuestas)

    @property
    def tokens_in(self) -> int:
        return sum(r.tokens_in for r in self.respuestas)

    @property
    def tokens_out(self) -> int:
        return sum(r.tokens_out for r in self.respuestas)

    @property
    def latencia_ms(self) -> int:
        return sum(r.latencia_ms for r in self.respuestas)

    @property
    def costo_usd(self) -> float:
        return sum(r.costo_usd for r in self.respuestas)


def extraer_json(texto: str | None) -> dict:
    """El primer objeto JSON del texto (tolera ```json ... ``` y texto alrededor)."""
    t = _FENCE.sub("", (texto or "").strip())
    try:
        valor = json.loads(t)
    except json.JSONDecodeError:
        ini, fin = t.find("{"), t.rfind("}")
        if ini < 0 or fin <= ini:
            raise ValueError("La respuesta no contiene un objeto JSON.") from None
        valor = json.loads(t[ini:fin + 1])
    if not isinstance(valor, dict):
        raise ValueError("La respuesta tiene que ser un objeto JSON.")
    return valor


def completar_json(
    cliente: ClienteLLM,
    tarea: str,
    mensajes: list[dict],
    modelo: type[M],
    verificar: Callable[[M], list[str]] | None = None,
    reintentos: int = 1,
    max_tokens: int | None = None,
) -> ResultadoEstructurado[M]:
    """Pide un JSON que valide contra `modelo`. `verificar` devuelve una lista de problemas
    (vacía si está bien); si hay problemas, se reintenta con el detalle."""
    historial = list(mensajes)
    respuestas: list[Respuesta] = []
    ultimo_error = ""
    for _ in range(reintentos + 1):
        r = cliente.completar(tarea, historial, max_tokens=max_tokens, json_mode=True)
        respuestas.append(r)
        try:
            valor = modelo.model_validate(extraer_json(r.texto))
            problemas = verificar(valor) if verificar else []
        except (ValueError, ValidationError) as e:
            problemas = [str(e)[:600]]
        if not problemas:
            return ResultadoEstructurado(valor, respuestas)
        ultimo_error = "; ".join(problemas)
        historial = historial + [
            {"role": "assistant", "content": r.texto or ""},
            {"role": "user", "content": "Tu respuesta no cumple el formato pedido: " + ultimo_error
                                        + ". Devolvé solo el objeto JSON corregido."},
        ]
    raise SalidaInvalida(f"Salida inválida después de {len(respuestas)} intentos: {ultimo_error}", respuestas)
