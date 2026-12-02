"""Evaluación sobre la cohorte sintética (tareas E de docs/PENDIENTES_MVP.md).

- `cohorte`   (E7): validez y diversidad del generador.
- `eventos`   (E2, H3): extractor LLM vs baseline de reglas, contra `gt_evento`.
- `resumenes` (E4, H2): resumen sobre el digest vs resumen sobre el historial crudo.

Por defecto todo corre sobre el split **dev**. El split **test** se mira una sola vez, al
final (E6), y hay que pedirlo explícitamente con `--split test`.
"""
