"""Cliente de LLM intercambiable: simulado, llama.cpp local o Groq (decisión D-27).

Los dos proveedores reales hablan la API de chat compatible con OpenAI
(`POST {base_url}/chat/completions`), así que el mismo código sirve para los dos y el
proveedor se elige por configuración (`src/llm/config.py`). Se usa `requests` directo,
sin SDK, para que cada paso del pedido quede a la vista.

Qué hace `ClienteLLM.completar`:
1. Llama al proveedor principal.
2. Si falla por conexión, timeout, 429 o 5xx y hay respaldo, repite el pedido con el respaldo.
3. Registra cada intento en `LlmRun` (tarea, `proveedor:modelo`, tokens, USD, latencia, error).

El loop del agente (cuándo ejecutar tools, cuántos pasos) no vive acá: este módulo hace
una sola llamada por vez.
"""
import json
import time
from dataclasses import dataclass, field
from typing import Callable, Protocol

import requests
from sqlalchemy import Engine
from sqlmodel import Session

from src.llm.config import (
    GROQ,
    LOCAL,
    MODOS,
    SIMULADO,
    ConfigProveedor,
    ErrorConfiguracion,
    cargar_dotenv,
    config_proveedor,
)
from src.treatment.models import LlmRun


class ErrorLLM(Exception):
    """El proveedor rechazó el pedido (no se reintenta con el respaldo)."""


class ErrorConexion(ErrorLLM):
    """El proveedor no respondió: conexión, timeout, 429 o 5xx (sí se reintenta con el respaldo)."""


@dataclass(frozen=True)
class LlamadaTool:
    id: str
    nombre: str
    argumentos: dict | None          # None si el modelo devolvió un JSON inválido
    argumentos_crudos: str = ""


@dataclass
class Respuesta:
    texto: str | None
    tool_calls: list[LlamadaTool] = field(default_factory=list)
    tokens_in: int = 0
    tokens_out: int = 0
    latencia_ms: int = 0
    costo_usd: float = 0.0
    proveedor: str = ""
    modelo: str = ""
    fin: str | None = None           # finish_reason: "stop", "tool_calls", "length"…
    uso_respaldo: bool = False
    llm_run_id: int | None = None    # fila de LlmRun de este intento (si hay base)

    def mensaje_asistente(self) -> dict:
        """El turno del asistente en formato OpenAI, para agregarlo al historial."""
        msg: dict = {"role": "assistant", "content": self.texto or ""}
        if self.tool_calls:
            msg["tool_calls"] = [
                {"id": t.id, "type": "function",
                 "function": {"name": t.nombre, "arguments": t.argumentos_crudos or json.dumps(t.argumentos or {})}}
                for t in self.tool_calls
            ]
        return msg


class Proveedor(Protocol):
    nombre: str
    modelo: str

    def completar(self, mensajes: list[dict], tools: list[dict] | None = None,
                  max_tokens: int = 800, temperatura: float = 0.0, json_mode: bool = False) -> Respuesta: ...


# Transporte HTTP inyectable (en los tests se reemplaza por uno falso).
Transporte = Callable[[str, dict, dict, float], tuple[int, dict]]


def _post_requests(url: str, headers: dict, cuerpo: dict, timeout: float) -> tuple[int, dict]:
    try:
        r = requests.post(url, headers=headers, json=cuerpo, timeout=timeout)
    except (requests.ConnectionError, requests.Timeout) as e:
        raise ErrorConexion(f"No se pudo conectar con {url}: {e}") from e
    try:
        datos = r.json()
    except ValueError:
        datos = {"error": {"message": r.text[:500]}}
    return r.status_code, datos


def _parsear_tool_calls(crudas: list[dict] | None) -> list[LlamadaTool]:
    llamadas = []
    for i, tc in enumerate(crudas or []):
        fn = tc.get("function") or {}
        args_crudos = fn.get("arguments") or "{}"
        try:
            args = json.loads(args_crudos) if isinstance(args_crudos, str) else dict(args_crudos)
            if not isinstance(args, dict):
                args = None
        except (json.JSONDecodeError, TypeError, ValueError):
            args = None
        llamadas.append(LlamadaTool(
            id=tc.get("id") or f"call_{i}", nombre=fn.get("name") or "",
            argumentos=args, argumentos_crudos=args_crudos if isinstance(args_crudos, str) else json.dumps(args_crudos),
        ))
    return llamadas


class ProveedorOpenAICompat:
    """llama.cpp (`llama-server`) o Groq, por su API compatible con OpenAI."""

    def __init__(self, config: ConfigProveedor, transporte: Transporte | None = None):
        self.config = config
        self.nombre = config.nombre
        self.modelo = config.modelo
        self._post = transporte or _post_requests

    def completar(self, mensajes: list[dict], tools: list[dict] | None = None,
                  max_tokens: int = 800, temperatura: float = 0.0, json_mode: bool = False) -> Respuesta:
        cuerpo: dict = {"model": self.modelo, "messages": mensajes,
                        "max_tokens": max_tokens, "temperature": temperatura}
        if tools:
            cuerpo["tools"] = tools
        if json_mode:  # llama.cpp y Groq restringen la salida a un objeto JSON
            cuerpo["response_format"] = {"type": "json_object"}
        headers = {"Content-Type": "application/json"}
        if self.config.api_key:
            headers["Authorization"] = f"Bearer {self.config.api_key}"

        t0 = time.perf_counter()
        status, datos = self._post(f"{self.config.base_url}/chat/completions", headers, cuerpo,
                                   self.config.timeout_s)
        latencia_ms = int((time.perf_counter() - t0) * 1000)

        if status == 429 or status >= 500:
            raise ErrorConexion(f"{self.nombre} respondió {status}: {_mensaje_error(datos)}")
        if status >= 400:
            raise ErrorLLM(f"{self.nombre} rechazó el pedido ({status}): {_mensaje_error(datos)}")
        try:
            eleccion = datos["choices"][0]
            mensaje = eleccion["message"]
        except (KeyError, IndexError, TypeError) as e:
            raise ErrorLLM(f"Respuesta inesperada de {self.nombre}: {str(datos)[:300]}") from e

        uso = datos.get("usage") or {}
        tokens_in = int(uso.get("prompt_tokens") or 0)
        tokens_out = int(uso.get("completion_tokens") or 0)
        return Respuesta(
            texto=mensaje.get("content"),
            tool_calls=_parsear_tool_calls(mensaje.get("tool_calls")),
            tokens_in=tokens_in, tokens_out=tokens_out, latencia_ms=latencia_ms,
            costo_usd=self.config.costo(tokens_in, tokens_out, latencia_ms),
            proveedor=self.nombre, modelo=self.modelo, fin=eleccion.get("finish_reason"),
        )


def _mensaje_error(datos: dict) -> str:
    err = datos.get("error") if isinstance(datos, dict) else None
    if isinstance(err, dict):
        return str(err.get("message") or err)[:300]
    return str(err or datos)[:300]


class ClienteSimulado:
    """Proveedor falso: devuelve respuestas guionadas en orden y guarda los pedidos.

    Sirve para tests, para desarrollar la UI y para mostrar el flujo sin gastar nada.
    Sin guion, responde un texto fijo que avisa que es una simulación.
    """

    nombre = SIMULADO
    modelo = "guion"

    def __init__(self, guion: list[Respuesta | Exception] | None = None):
        self.guion = list(guion or [])
        self.pedidos: list[dict] = []

    def completar(self, mensajes: list[dict], tools: list[dict] | None = None,
                  max_tokens: int = 800, temperatura: float = 0.0, json_mode: bool = False) -> Respuesta:
        self.pedidos.append({"mensajes": mensajes, "tools": tools, "max_tokens": max_tokens,
                             "json_mode": json_mode})
        if not self.guion:
            return Respuesta(texto="[modo simulado] No hay un modelo conectado (LLM_MODO=simulado).",
                             proveedor=self.nombre, modelo=self.modelo, fin="stop")
        siguiente = self.guion.pop(0)
        if isinstance(siguiente, Exception):
            raise siguiente
        siguiente.proveedor = siguiente.proveedor or self.nombre
        siguiente.modelo = siguiente.modelo or self.modelo
        return siguiente


class ClienteLLM:
    """Principal + respaldo opcional + traza en `LlmRun`."""

    def __init__(self, principal: Proveedor, respaldo: Proveedor | None = None,
                 engine: Engine | None = None, max_tokens: int = 800):
        self.principal = principal
        self.respaldo = respaldo
        self.engine = engine
        self.max_tokens = max_tokens

    def completar(self, tarea: str, mensajes: list[dict], tools: list[dict] | None = None,
                  max_tokens: int | None = None, temperatura: float = 0.0, json_mode: bool = False) -> Respuesta:
        max_tokens = max_tokens or self.max_tokens
        args = (tarea, mensajes, tools, max_tokens, temperatura, json_mode)
        try:
            r = self._intento(self.principal, *args)
        except ErrorConexion:
            if self.respaldo is None:
                raise
            r = self._intento(self.respaldo, *args)
            r.uso_respaldo = True
        return r

    def _intento(self, proveedor: Proveedor, tarea, mensajes, tools, max_tokens, temperatura, json_mode) -> Respuesta:
        t0 = time.perf_counter()
        try:
            r = proveedor.completar(mensajes, tools=tools, max_tokens=max_tokens, temperatura=temperatura,
                                    json_mode=json_mode)
        except ErrorLLM as e:
            self._registrar(tarea, proveedor, latencia_ms=int((time.perf_counter() - t0) * 1000), error=str(e))
            raise
        r.llm_run_id = self._registrar(tarea, proveedor, r)
        return r

    def _registrar(self, tarea: str, proveedor: Proveedor, r: Respuesta | None = None,
                   latencia_ms: int = 0, error: str | None = None) -> int | None:
        if self.engine is None:
            return None
        run = LlmRun(
            tarea=tarea, modelo=f"{proveedor.nombre}:{proveedor.modelo}",
            tokens_in=r.tokens_in if r else 0, tokens_out=r.tokens_out if r else 0,
            costo_usd=r.costo_usd if r else 0.0, latencia_ms=r.latencia_ms if r else latencia_ms,
            ok=error is None, error=error[:500] if error else None,
        )
        with Session(self.engine) as s:
            s.add(run)
            s.commit()
            return run.id


def _proveedor(modo: str, env: dict, prefijo: str) -> Proveedor:
    if modo == SIMULADO:
        return ClienteSimulado()
    return ProveedorOpenAICompat(config_proveedor(modo, env, prefijo))


def crear_cliente(engine: Engine | None = None, env: dict | None = None) -> ClienteLLM:
    """Cliente según `LLM_MODO` (default: simulado) y `LLM_RESPALDO` (opcional)."""
    import os
    if env is None:
        cargar_dotenv()
        env = dict(os.environ)
    modo = (env.get("LLM_MODO") or SIMULADO).strip().lower()
    if modo not in MODOS:
        raise ErrorConfiguracion(f"LLM_MODO={modo!r} inválido. Opciones: {', '.join(MODOS)}.")
    principal = _proveedor(modo, env, "LLM_")
    respaldo = None
    modo_respaldo = (env.get("LLM_RESPALDO") or "").strip().lower()
    if modo_respaldo:
        if modo_respaldo not in (LOCAL, GROQ):
            raise ErrorConfiguracion(f"LLM_RESPALDO={modo_respaldo!r} inválido. Opciones: local, groq.")
        respaldo = _proveedor(modo_respaldo, env, "LLM_RESPALDO_")
    max_tokens = int(env.get("LLM_MAX_TOKENS") or 3000)
    return ClienteLLM(principal, respaldo, engine=engine, max_tokens=max_tokens)
