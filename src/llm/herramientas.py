"""Adaptador de definiciones de herramientas al formato de la API compatible con OpenAI.

Las tools del agente (ej. `src.agents.prospecto.HERRAMIENTA`) se escriben con la forma
`{"name", "description", "input_schema", "strict"}` (la de Anthropic, que se usó antes de D-27).
llama.cpp y Groq esperan `{"type": "function", "function": {"name", "description", "parameters"}}`.
`strict` se omite: no todos los servidores lo aceptan, y la validación de los argumentos se
hace igual en el código de cada herramienta.
"""


def a_formato_openai(herramienta: dict) -> dict:
    """Convierte una definición estilo Anthropic (o la devuelve igual si ya es estilo OpenAI)."""
    if herramienta.get("type") == "function" and "function" in herramienta:
        return herramienta
    faltan = {"name", "input_schema"} - herramienta.keys()
    if faltan:
        raise ValueError(f"Definición de herramienta incompleta, falta: {', '.join(sorted(faltan))}.")
    return {
        "type": "function",
        "function": {
            "name": herramienta["name"],
            "description": herramienta.get("description", ""),
            "parameters": herramienta["input_schema"],
        },
    }


def herramientas_openai(herramientas: list[dict]) -> list[dict]:
    return [a_formato_openai(h) for h in herramientas]
