"""Prueba rápida del proveedor configurado (no usa la base de tratamiento).

    python -m src.llm "¿Para qué sirve el paracetamol? Respondé en una frase."
    python -m src.llm --tool "¿Qué dice el prospecto del Sintrom sobre el alcohol?"

`--tool` agrega una herramienta de prueba para verificar que el modelo y el servidor
(llama.cpp con `--jinja`, o Groq) devuelven `tool_calls`.
"""
import argparse
import sys

from src.llm.cliente import ErrorLLM, crear_cliente
from src.llm.config import ErrorConfiguracion

TOOL_PRUEBA = {
    "type": "function",
    "function": {
        "name": "consultar_prospecto",
        "description": "Devuelve una sección del prospecto de un medicamento del esquema del paciente.",
        "parameters": {
            "type": "object",
            "properties": {
                "medicacion_id": {"type": "string", "description": "Ej. med:1"},
                "seccion": {"type": "string", "enum": ["para_que_sirve", "como_tomarlo", "interacciones"]},
            },
            "required": ["medicacion_id", "seccion"],
        },
    },
}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Llama una vez al LLM configurado en LLM_MODO.")
    ap.add_argument("pregunta")
    ap.add_argument("--tool", action="store_true", help="Ofrece una tool de prueba al modelo.")
    args = ap.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")

    try:
        cliente = crear_cliente()
        mensajes = [{"role": "system", "content": "Respondé en español rioplatense, breve."},
                    {"role": "user", "content": args.pregunta}]
        if args.tool:
            mensajes[0]["content"] += " El paciente tiene en su esquema med:1 SINTROM (acenocumarol)."
        r = cliente.completar("prueba_cli", mensajes, tools=[TOOL_PRUEBA] if args.tool else None)
    except (ErrorConfiguracion, ErrorLLM) as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1

    print(r.texto or "(sin texto)")
    for t in r.tool_calls:
        print(f"→ tool_call: {t.nombre}({t.argumentos if t.argumentos is not None else t.argumentos_crudos})")
    print(f"\n[{r.proveedor}:{r.modelo}{' (respaldo)' if r.uso_respaldo else ''}] "
          f"tokens {r.tokens_in} → {r.tokens_out} · {r.latencia_ms} ms · USD {r.costo_usd:.6f} · fin={r.fin}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
