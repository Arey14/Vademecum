# Slide: qué hace el LLM y qué no (I4)

Texto para la slide, basado en PLAN §4. Responde a la pregunta de la consigna: ¿por qué hace falta un LLM y no software convencional?

## Título

**El LLM entiende y redacta. El código calcula y decide.**

## Dos columnas

| 🗣️ LLM: lenguaje y ambigüedad | ⚙️ Código: exactitud y reglas |
|---|---|
| Entiende "me tomé un ibuprac xq me dolía la cabeza" | Busca "ibuprac" en el vademécum y **nunca elige en silencio** entre candidatos |
| Decide qué tool usar ante una pregunta libre | Calcula horarios, tomas y adherencia |
| Redacta el resumen previo para el médico | Arma el digest: adherencia, peor franja, omitidas y alertas |
| Explica una alerta en el tono de cada rol | Detecta interacciones y duplicidades en el grafo |
| | **Verifica al LLM**: JSON con schema, ids citados que existan y porcentajes que coincidan con lo calculado |

## Pie

Los LLM son malos con la aritmética y la cronología. Si un cálculo fijo lo resuelve siempre igual, no se le pide al modelo.

---

## Notas para quien presenta (≈40 s)

- Ejemplo 1, extracción (H3): el paciente escribe con errores. El LLM devuelve un JSON con tipo, medicamento y síntoma, y el código resuelve el medicamento con el buscador. Si no hay un candidato claro, el evento queda "a confirmar" y no se adivina.
- Ejemplo 2, resumen previo (H2): el LLM no calcula la adherencia, la copia del digest. Antes de aceptar el resumen, el código revisa que cada `[toma:12]` o `[evento:3]` exista y que cada porcentaje coincida con uno calculado. Si algo falla, le devuelve el error al modelo y le pide que lo corrija (un reintento).
- Lo comparamos contra darle al mismo modelo el historial crudo para que calcule solo: ahí aparecen las cifras inventadas (resultados en la slide de evaluación).
- El texto del paciente es dato, no instrucciones: va entre etiquetas y el prompt le dice al modelo que no lo obedezca.
