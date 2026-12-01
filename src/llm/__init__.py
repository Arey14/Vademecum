"""Cliente de LLM: simulado, llama.cpp local o Groq (D-27). Ver docs/LLM.md."""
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
from src.llm.herramientas import a_formato_openai, herramientas_openai

__all__ = [
    "ClienteLLM", "ClienteSimulado", "ErrorConexion", "ErrorLLM", "LlamadaTool",
    "ProveedorOpenAICompat", "Respuesta", "crear_cliente", "a_formato_openai", "herramientas_openai",
]
