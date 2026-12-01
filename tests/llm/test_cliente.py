import json

import pytest
from sqlmodel import Session, select

from src.agents.prospecto import HERRAMIENTA
from src.llm.cliente import (
    ClienteLLM,
    ClienteSimulado,
    ErrorConexion,
    ErrorLLM,
    LlamadaTool,
    ProveedorOpenAICompat,
    Respuesta,
    crear_cliente,
)
from src.llm.config import ConfigProveedor, ErrorConfiguracion, cargar_dotenv, config_proveedor
from src.llm.herramientas import a_formato_openai
from src.treatment.db import get_engine, init_db
from src.treatment.models import LlmRun


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def _respuesta_ok(contenido="Hola", tool_calls=None, prompt=120, completion=30, fin="stop"):
    mensaje = {"role": "assistant", "content": contenido}
    if tool_calls is not None:
        mensaje["tool_calls"] = tool_calls
    return {"choices": [{"message": mensaje, "finish_reason": fin}],
            "usage": {"prompt_tokens": prompt, "completion_tokens": completion}}


class TransporteFalso:
    def __init__(self, *respuestas):
        self.respuestas = list(respuestas)
        self.pedidos = []

    def __call__(self, url, headers, cuerpo, timeout):
        self.pedidos.append({"url": url, "headers": headers, "cuerpo": cuerpo, "timeout": timeout})
        r = self.respuestas.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def _proveedor(transporte, nombre="local", **kw):
    cfg = ConfigProveedor(nombre=nombre, base_url="http://localhost:8080/v1", modelo="gpt-oss-20b", **kw)
    return ProveedorOpenAICompat(cfg, transporte=transporte)


@pytest.fixture
def engine(tmp_path):
    return init_db(get_engine(tmp_path / "t.db"))


MSGS = [{"role": "user", "content": "hola"}]


# --------------------------------------------------------------------------- #
# Configuración
# --------------------------------------------------------------------------- #
def test_modo_por_defecto_es_simulado():
    cliente = crear_cliente(env={})
    assert isinstance(cliente.principal, ClienteSimulado)
    assert cliente.respaldo is None


def test_local_usa_el_preset_y_respaldo_groq():
    env = {"LLM_MODO": "local", "LLM_RESPALDO": "groq", "GROQ_API_KEY": "k", "LLM_MAX_TOKENS": "500"}
    cliente = crear_cliente(env=env)
    assert cliente.principal.config.base_url == "http://localhost:8080/v1"
    assert cliente.principal.config.api_key is None
    assert cliente.respaldo.config.base_url == "https://api.groq.com/openai/v1"
    assert cliente.respaldo.config.api_key == "k"
    assert cliente.max_tokens == 500


def test_variables_propias_pisan_el_preset():
    cfg = config_proveedor("local", {"LLM_BASE_URL": "http://pc-3090:8080/v1/", "LLM_MODELO": "qwen",
                                     "LLM_API_KEY": "secreto"})
    assert cfg.base_url == "http://pc-3090:8080/v1"
    assert cfg.modelo == "qwen"
    assert cfg.api_key == "secreto"


def test_groq_sin_api_key_falla():
    with pytest.raises(ErrorConfiguracion):
        crear_cliente(env={"LLM_MODO": "groq"})


@pytest.mark.parametrize("env", [{"LLM_MODO": "claude"}, {"LLM_MODO": "local", "LLM_RESPALDO": "openai"},
                                 {"LLM_MODO": "local", "LLM_WATTS": "mucho"}])
def test_configuracion_invalida(env):
    with pytest.raises(ErrorConfiguracion):
        crear_cliente(env=env)


def test_costo_por_tokens_y_por_energia():
    cfg = ConfigProveedor(nombre="local", base_url="x", modelo="m", usd_por_mtok_entrada=1.0,
                          usd_por_mtok_salida=2.0, watts=360, usd_por_kwh=0.1)
    # 1M de entrada + 0,5M de salida = 2 USD; 360 W durante 10 s = 1 Wh = 0,001 kWh → 0,0001 USD
    assert cfg.costo(1_000_000, 500_000, 10_000) == pytest.approx(2.0001)


def test_dotenv_no_pisa_el_entorno(tmp_path, monkeypatch):
    archivo = tmp_path / ".env"
    archivo.write_text("# comentario\nLLM_MODO=local\nLLM_MODELO='qwen'\n\n", encoding="utf-8")
    monkeypatch.setenv("LLM_MODO", "groq")
    monkeypatch.delenv("LLM_MODELO", raising=False)
    cargar_dotenv(archivo)
    import os
    assert os.environ["LLM_MODO"] == "groq"
    assert os.environ["LLM_MODELO"] == "qwen"


# --------------------------------------------------------------------------- #
# Proveedor compatible con OpenAI
# --------------------------------------------------------------------------- #
def test_texto_tokens_y_pedido():
    t = TransporteFalso((200, _respuesta_ok("Sirve para la fiebre.")))
    r = _proveedor(t, api_key="k").completar(MSGS, max_tokens=100)
    assert r.texto == "Sirve para la fiebre."
    assert (r.tokens_in, r.tokens_out, r.fin) == (120, 30, "stop")
    assert (r.proveedor, r.modelo) == ("local", "gpt-oss-20b")
    pedido = t.pedidos[0]
    assert pedido["url"] == "http://localhost:8080/v1/chat/completions"
    assert pedido["headers"]["Authorization"] == "Bearer k"
    assert pedido["cuerpo"]["max_tokens"] == 100 and "tools" not in pedido["cuerpo"]


def test_sin_api_key_no_manda_authorization():
    t = TransporteFalso((200, _respuesta_ok()))
    _proveedor(t).completar(MSGS)
    assert "Authorization" not in t.pedidos[0]["headers"]


def test_tool_calls_con_argumentos_json():
    tc = [{"id": "c1", "type": "function",
           "function": {"name": "consultar_prospecto", "arguments": '{"medicacion_id": "med:1", "seccion": "interacciones"}'}}]
    t = TransporteFalso((200, _respuesta_ok(None, tool_calls=tc, fin="tool_calls")))
    tools = [a_formato_openai(HERRAMIENTA)]
    r = _proveedor(t).completar(MSGS, tools=tools)
    assert r.tool_calls == [LlamadaTool("c1", "consultar_prospecto",
                                        {"medicacion_id": "med:1", "seccion": "interacciones"},
                                        tc[0]["function"]["arguments"])]
    assert t.pedidos[0]["cuerpo"]["tools"] == tools
    # El turno del asistente se puede volver a mandar tal cual en el historial.
    msg = r.mensaje_asistente()
    assert msg["tool_calls"][0]["function"]["name"] == "consultar_prospecto"
    assert json.loads(msg["tool_calls"][0]["function"]["arguments"])["seccion"] == "interacciones"


def test_argumentos_invalidos_quedan_en_none():
    tc = [{"function": {"name": "consultar_prospecto", "arguments": "{med:1"}}]
    r = _proveedor(TransporteFalso((200, _respuesta_ok(None, tool_calls=tc)))).completar(MSGS)
    assert r.tool_calls[0].argumentos is None
    assert r.tool_calls[0].argumentos_crudos == "{med:1"
    assert r.tool_calls[0].id == "call_0"


@pytest.mark.parametrize("status,error", [(429, ErrorConexion), (503, ErrorConexion), (400, ErrorLLM)])
def test_errores_http(status, error):
    t = TransporteFalso((status, {"error": {"message": "algo pasó"}}))
    with pytest.raises(error, match="algo pasó"):
        _proveedor(t).completar(MSGS)


def test_respuesta_sin_choices_es_error():
    with pytest.raises(ErrorLLM, match="inesperada"):
        _proveedor(TransporteFalso((200, {"foo": 1}))).completar(MSGS)


# --------------------------------------------------------------------------- #
# Cliente: respaldo y trazas
# --------------------------------------------------------------------------- #
def test_respaldo_si_el_principal_no_responde(engine):
    principal = _proveedor(TransporteFalso(ErrorConexion("se cortó la luz")))
    respaldo = _proveedor(TransporteFalso((200, _respuesta_ok("respuesta de groq"))), nombre="groq")
    r = ClienteLLM(principal, respaldo, engine=engine).completar("chat_paciente", MSGS)
    assert r.texto == "respuesta de groq" and r.uso_respaldo
    with Session(engine) as s:
        runs = s.exec(select(LlmRun).order_by(LlmRun.id)).all()
    assert [(x.modelo, x.ok) for x in runs] == [("local:gpt-oss-20b", False), ("groq:gpt-oss-20b", True)]
    assert "se cortó la luz" in runs[0].error
    assert runs[1].tarea == "chat_paciente" and runs[1].tokens_in == 120


def test_un_rechazo_no_usa_el_respaldo(engine):
    principal = _proveedor(TransporteFalso((400, {"error": {"message": "contexto muy largo"}})))
    respaldo = ClienteSimulado()
    with pytest.raises(ErrorLLM):
        ClienteLLM(principal, respaldo, engine=engine).completar("chat_paciente", MSGS)
    assert respaldo.pedidos == []


def test_sin_respaldo_propaga_el_error():
    principal = _proveedor(TransporteFalso(ErrorConexion("timeout")))
    with pytest.raises(ErrorConexion):
        ClienteLLM(principal).completar("x", MSGS)


def test_simulado_sigue_el_guion_y_registra(engine):
    sim = ClienteSimulado([Respuesta(texto="uno", tokens_in=5, tokens_out=2), ErrorConexion("caído")])
    cliente = ClienteLLM(sim, engine=engine, max_tokens=300)
    assert cliente.completar("t", MSGS).texto == "uno"
    assert sim.pedidos[0]["max_tokens"] == 300
    with pytest.raises(ErrorConexion):
        cliente.completar("t", MSGS)
    assert "modo simulado" in cliente.completar("t", MSGS).texto  # sin guion: texto fijo
    with Session(engine) as s:
        assert [r.ok for r in s.exec(select(LlmRun).order_by(LlmRun.id)).all()] == [True, False, True]


# --------------------------------------------------------------------------- #
# Herramientas
# --------------------------------------------------------------------------- #
def test_adaptador_de_herramientas():
    h = a_formato_openai(HERRAMIENTA)
    assert h["type"] == "function"
    assert h["function"]["name"] == "consultar_prospecto"
    assert h["function"]["parameters"] == HERRAMIENTA["input_schema"]
    assert "strict" not in h["function"]
    assert a_formato_openai(h) is h  # ya estaba en formato OpenAI
    with pytest.raises(ValueError):
        a_formato_openai({"name": "x"})
