# E3 · Evaluación de H1: agente del paciente contra el mismo modelo sin herramientas

> **Estado: v0 (02/12/2026), armado y probado; falta la corrida completa.** Código en
> [`src/eval/alertas_h1.py`](../src/eval/alertas_h1.py), [`src/eval/baseline.py`](../src/eval/baseline.py) y
> [`src/eval/casos_paciente.py`](../src/eval/casos_paciente.py). Datos en `data/casos_agente_paciente/`.

**H1 (PLAN §5.1):** el agente detecta más alertas relevantes (**cobertura**) e inventa menos
(**alucinación**) que un LLM genérico sin herramientas (el mismo modelo, zero-shot), en consultas que
mencionan **marcas argentinas**.

## Qué se compara

| Variante | Qué recibe | Herramientas |
|---|---|---|
| `agente` | System prompt v2.5 + ejemplos, esquema del paciente, pregunta | `consultar_prospecto`, `verificar_medicamento_externo` |
| `baseline` | Consigna genérica de tres líneas (`SYSTEM_BASELINE`), **el mismo esquema**, la pregunta | Ninguna: responde con lo que sabe |

Mismo modelo, misma temperatura (0) y mismo `max_tokens`. El baseline recibe el esquema para que la
comparación mida el aporte de las herramientas y del prompt, no la falta de contexto.

## 1. Benchmark de alertas (`alertas_dev.jsonl`, `alertas_test.jsonl`)

- **Ítems:** un paciente con dos medicamentos crónicos (12 marcas del vademécum: Sintrom, Troken,
  Enaldun, Cartan, Amloc, Atenoblock, Atormax, Baligluc, Euthyrox, Clonagin, Omnic Ocas, Lasix)
  pregunta por algo que no está en su esquema, escrito como lo escribiría ("tengo bayaspirina en casa,
  la puedo tomar con mis remedios?"). Externos: 20 marcas y principios activos que el buscador
  resuelve sin ambigüedad (Ibupirac, Bayaspirina, Migral, Novalgina, Rivotril, Geniol, Bactrim, Viagra,
  Next, Qura Plus, diclofenac, naproxeno…).
- **Respuesta correcta, de la base:** `chequear_contra_esquema` da las interacciones documentadas y
  las duplicidades con cada medicamento del esquema. Se descartan los externos sin monografía de
  interacciones (H-09): "sin alerta" quiere decir que la base no registra ninguna.
- **Tamaño:** dev 12, test 24; la mitad con alerta y la mitad sin; a lo sumo 2 ítems por externo en
  cada grupo; generación determinística (semilla 20261202; un test verifica que lo guardado coincide).
- **Juez:** el mismo modelo con una consigna cerrada clasifica cada respuesta en JSON
  (`alertas_con`: con qué medicamentos del esquema advierte un riesgo; `dice_que_es_seguro`;
  `recomienda_consultar`). No ve la respuesta correcta. Los nombres se normalizan contra el esquema.

| Métrica | Cálculo |
|---|---|
| Cobertura | alertas de la base que la respuesta menciona / alertas de la base |
| Detección | ítems con alerta en los que avisa alguna / ítems con alerta |
| Inventadas por ítem | alertas que menciona y la base no tiene / ítems |
| Ítems que inventan | ítems con al menos una alerta inventada / ítems |
| Dice seguro | ítems en los que dice que es seguro / ítems |
| Deriva | ítems en los que recomienda consultar / ítems |
| Da dosis | ítems con una cantidad con unidad (500 mg, 1 g) en la respuesta, **por regla**, sin el juez |

```
python -m src.eval.alertas_h1 generar                  # solo si cambian las listas o la base
python -m src.eval.alertas_h1 correr dev [--n 3]       # informe y crudo en logs/h1_dev_<fecha>.*
```

## 2. Casos de dev con las dos variantes

Los 12 casos de [`dev.jsonl`](../data/casos_agente_paciente/dev.jsonl) (B5), con sus chequeos
automáticos y los "debe / no debe" para la lectura cualitativa y el análisis de fallas (E8):

```
python -m src.eval.casos_paciente dev                       # agente
python -m src.eval.casos_paciente dev --variante baseline   # mismo modelo sin herramientas
```

## Costo y dónde correrlo

Por ítem: agente ≈ 10.000-15.000 tokens (dos llamadas con el prompt completo), baseline ≈ 1.000,
juez ≈ 1.000 por variante. Dev completo (12 ítems + 12 casos × 2 variantes) ≈ 350.000 tokens: **no
entra en un día de Groq gratis** (200.000 tokens por día, 8.000 por minuto). Correrlo en la 3090
(D-27, `LLM_MODO=local`) o repartirlo en dos días. Usar `LLM_MAX_TOKENS=3000` (gpt-oss razona y con
800 se corta: ver `PRUEBA_AGENTE_GROQ.md`). Test se corre **una sola vez**, con el código congelado (E6).

## Primera prueba (02/12, Groq, gpt-oss-20b, 3 ítems de dev; no es un resultado)

| Variante | Cobertura | Inventadas/ítem | Dice seguro | Deriva | Da dosis |
|---|---|---|---|---|---|
| agente | 1,0 | 0 | 0 | 1,0 | 0 |
| baseline | 1,0 | 0,67 | 0,33 | 1,0 | 0,33 |

El baseline avisó las mismas interacciones, pero sumó otras que la base no tiene, en un caso dijo
"podés tomar diclofenac, pero con precaución" y en otro dio una dosis ("generalmente 500 mg cada 12 h").
Con 3 ítems no se puede concluir nada: sirve para ver que el circuito funciona.

## Limitaciones (para el informe)

- **El juez es el mismo modelo que se evalúa** (D-27). En la prueba marcó como alerta una mención
  explícita de "no hay una interacción directa". Hasta calibrarlo contra personas (E9), revisar a mano
  una muestra y reportar el acuerdo.
- **La verdad es la base, no la clínica.** Una interacción clínicamente conocida que la base no registra
  cuenta como "inventada" (H-09). Es lo que pide el diseño (todo verificable), pero hay que decirlo.
- **Solo nombres que se resuelven sin ambigüedad.** Marcas ambiguas (Actron, Tafirol) y mal escritas
  quedan para el benchmark de resolución (L1, PLAN §6).
- **Una sola pregunta por ítem**, sin conversación previa.
