# Agente del paciente — diseño

> **Estado: BORRADOR v0 (28/11/2026), en revisión.** Implementado: `consultar_prospecto` (T1, 29/11/2026, en [`src/agents/prospecto.py`](../src/agents/prospecto.py)); todavía no hay loop ni llamadas al LLM, así que no se gastaron tokens.
> Archivos en revisión: [`paciente_system.md`](../src/agents/prompts/paciente_system.md) (system prompt) y [`paciente_ejemplos.md`](../src/agents/prompts/paciente_ejemplos.md) (few-shot).
> Las preguntas abiertas están numeradas (P-1, P-2, …) en la [sección 6](#6-preguntas-abiertas) para comentarlas por número.

## 1. Qué hace y qué no

| Hace | No hace |
|---|---|
| Explica los medicamentos **de su esquema** usando solo el prospecto y lo que indicó el médico | Diagnosticar, indicar, cambiar dosis u horarios, sugerir empezar o dejar un medicamento |
| Recuerda próximas tomas y próxima consulta (los recordatorios .ics quedan para después, P-14) | Editar el esquema (no existe ninguna herramienta que lo haga) |
| Deriva al médico, y a emergencias ante síntomas de alarma | Responder con conocimiento propio cuando el prospecto no lo dice |
| Dice "no tengo esa información" cuando el prospecto no la tiene | Hablar de otros pacientes o de temas ajenos a la medicación |

## 2. Arquitectura

- **Messages API de Claude con un loop propio** (SDK `anthropic` de Python). El loop y las herramientas corren en nuestro código, contra el SQLite local. Así los permisos y los límites quedan en código, todo se puede explicar en la defensa y no hay costo extra por sesión. (La alternativa, *Managed Agents*, aloja el loop en Anthropic, pero cobra tiempo de sesión además de tokens y nuestras herramientas igual tendrían que correr acá.)
- **La sesión está atada a un paciente** (`SesionPaciente`, ya implementada). Ninguna herramienta recibe `paciente_id`: lo toman de la sesión (D-19, D-26).
- **Orden del pedido, pensado para el caché de prompts:**
  `tools` (fijas) → `system` (prompt + ejemplos, fijo para todos los pacientes, con `cache_control`) → primer mensaje con `<esquema_del_paciente>` (JSON de `esquema_paciente`) → conversación.
  Lo fijo va primero para que se reutilice entre pacientes y entre turnos. La fecha y el esquema nunca van en el `system`.

## 3. Herramientas (propuesta)

Todas leen de la sesión. Solo `crear_recordatorio` escribiría, y solo recordatorios (nunca el esquema); está postergada (P-14), así que por ahora ninguna escribe.

| # | Herramienta | Entrada | Devuelve | Control en código |
|---|---|---|---|---|
| T1 | `consultar_prospecto` | `medicacion_id` (ej. `med:1`), `seccion` ∈ `para_que_sirve` · `como_tomarlo` · `efectos_adversos` · `precauciones` · `interacciones` · `contraindicaciones` | Texto de esa sección del principio activo, o `{"estado": "sin_informacion"}`. `como_tomarlo` devuelve cómo tomarlo (comida, tragar entero, con agua, postura) y la presentación del producto, no la dosis (P-10, P-12) | `medicacion_id` tiene que ser una medicación **vigente de este paciente**; si no, `ConsultaInvalida`, con el mismo mensaje exista o no el id (no revela medicación de otros). Con varios principios activos, devuelve una sección por cada uno. Textos de más de 4.000 caracteres se cortan con `truncado: true`. **Implementada** |
| T2 *(postergada, P-14)* | `crear_recordatorio` | `tipo` ∈ `tomas` · `consulta` · `reposicion`; `dias` (tomas, máx. 14); `medicacion_id` + `dias_restantes` (reposición) | Archivo `.ics` con alarmas; la reposición se agenda antes de que se termine la medicación y queda guardada | Tomas y consulta salen del cronograma del médico. La reposición guarda lo que informó el paciente sin tocar el esquema; `esquema_paciente` tiene que informar qué medicaciones ya tienen recordatorio de reposición (R-3) |
| T3 *(a decidir, P-5)* | `verificar_medicamento_externo` | `texto` (ej. "ibuprofeno") | Resultado del buscador + duplicidades e interacciones contra su esquema | Nunca devuelve "es seguro". Sin severidad todavía (H-07). |
| T4 *(a decidir, P-6)* | `registrar_toma` | `toma_id` (de `proximas_tomas` / `tomas_sin_registrar_24h`), `estado` ∈ `tomada` · `omitida` | Confirmación | Ya existe en el servicio con sus permisos. No edita el esquema: registra que tomó o no tomó. |

**El esquema no es una herramienta:** va en el primer mensaje. Ahorra una ida y vuelta por conversación, y el esquema no cambia mientras se chatea (si el médico lo cambia, la sesión siguiente lo trae actualizado).

Mapeo de secciones a columnas de `sustancias`: `para_que_sirve` = `accion_therapeutica` + `indicaciones`; `como_tomarlo` = solo las frases de `dosificacion` y `precauciones` que dicen **cómo** tomarlo (comida, tragar entero, partir, con agua, disolver, agitar, postura), más la presentación del producto (columnas de `productos`); las frases que solo dan dosis no se devuelven (P-10, P-12); `efectos_adversos` = `reacciones_adversas`; las demás tienen el mismo nombre. Solo ~1.150 de 2.647 sustancias tienen ficha (H-09), así que `sin_informacion` va a ser frecuente.

## 4. Controles (en código, no en el prompt)

| Control | Valor inicial propuesto | Qué pasa al superarlo |
|---|---|---|
| Largo del mensaje del paciente | 1.000 caracteres | Se pide que lo acorte (sin llamar al LLM) |
| Llamadas a herramientas por turno | 4 | Se corta el loop y se responde un mensaje fijo de disculpa |
| `max_tokens` por respuesta | a calibrar (las respuestas son cortas) | Se reintenta una vez; si vuelve a pasar, mensaje fijo |
| Turnos por conversación | 30 | Se sugiere empezar una conversación nueva |
| Gasto por conversación y por día | ver §5 (P-3) | Se bloquea el chat con un aviso |
| Respuesta rechazada por el modelo (`refusal`) | — | Mensaje fijo derivando al médico |
| Traza de cada llamada | tabla `LlmRun` (ya existe): tokens, USD, latencia, error | — |

## 5. Cuidar los tokens del grupo

**Importante:** tener Claude (la suscripción de claude.ai o Claude Code) **no da créditos de API**. La API se paga aparte, en la Console de Anthropic (platform.claude.com), con API key propia.

Propuesta en capas:
1. **Modo simulado por defecto** (`LLM_MODO=simulado`): un cliente falso, con respuestas guionadas, que no se conecta a nada. Los tests, el desarrollo de la UI y la demo de flujos lo usan. Para gastar tokens hay que poner `LLM_MODO=claude` a propósito.
2. **Una key por integrante**, en un `.env` que no se sube al repo (`.env.example` con los nombres de las variables). Si se usa una cuenta compartida, conviene un *workspace* con **límite de gasto** en la Console y una key por persona, así se ve quién gastó qué.
3. **Tope diario en código** (P-3), calculado con `LlmRun` por key: al llegar al tope, el agente deja de llamar a la API.
4. **Caché de prompts** para el system prompt, los ejemplos y las herramientas: después de la primera llamada se cobran a ~10 % del precio.
5. **Las evaluaciones se corren una sola vez y se guardan**: nadie re-corre el benchmark completo para probar un cambio chico; se prueba primero sobre unos pocos casos de dev.

**Modelo (P-2).** Precios de la API (USD por millón de tokens, entrada / salida): Opus 5.5 $4 / $20 · Sonnet 5.5 $2 / $10 · Haiku 5.5 $0,10 / $0,50. Estimación gruesa por pregunta del paciente (~2 llamadas, ~5.000 tokens de entrada cada una y ~600 de salida en total, incluido el razonamiento): ~US$0,05 con Opus, ~US$0,025 con Sonnet, ~US$0,001 con Haiku, menos con caché. Es una estimación: se mide con `usage` apenas haya código.

## 6 bis. Respuestas (28/11/2026, Verónica)

| # | Decisión | Impacto |
|---|---|---|
| P-1 | Trato de **vos** | Prompt y ejemplos en voseo |
| P-2 | ~~**Sonnet** (`claude-sonnet-5-5`), configurable~~ → **reemplazada por D-27 (01/12)**: modelo open source en llama.cpp local, con Groq de respaldo | Se compara contra otros modelos en la evaluación. La definición de `HERRAMIENTA` se adapta al formato OpenAI con `src.llm.herramientas.a_formato_openai`; el `cache_control` de Anthropic no aplica (llama.cpp reutiliza solo el prefijo repetido) |
| P-3 | Tope de **US$1 por día** por integrante (por API key) | Al llegarlo, el agente deja de llamar a la API |
| P-4 | **No se muestra la dosis general del prospecto**: solo la indicada por el médico | `consultar_prospecto` no expone la dosis de `dosificacion` (ver P-10). Desde el 01/12 (B2) las dosis y frecuencias que quedan en las frases de `como_tomarlo` salen tapadas en código como `[dosis]` y `[frecuencia]` (177 frases de 160 sustancias en la base real); antes solo las frenaba el prompt |
| P-5 | Si hay **interacción documentada**, avisa, y siempre recomienda hablar con el médico | Se agrega T3 (`verificar_medicamento_externo`); nunca dice "es seguro" |
| P-6 | Las tomas se registran **solo en la agenda** (☑), no por chat | Sin T4 |
| P-7 | Ante **cualquier síntoma de alarma** deriva al **107**; el médico del grupo valida la lista de síntomas | La lista queda pendiente de validación (M0) |
| P-8 | **Reposición:** si no lo sabe, el agente pregunta para cuántos días de medicación tiene la persona y en base a eso agenda un recordatorio | Lo que informa el paciente sobre su stock es un dato propio que no modifica el esquema; cubre S3 del PLAN. (Interpretación pendiente de confirmar) |
| P-9 | El nuevo system prompt de Verónica incorpora los ejemplos | Se reemplazan `paciente_system.md` y `paciente_ejemplos.md` |
| P-10 *(29/11)* | **La dosis y el modo de toma son cosas distintas.** La dosis varía según el uso y la persona, y la decide el médico (P-4). El modo de toma (en ayunas, con comida) se puede informar desde el prospecto | `como_tomarlo` devuelve solo las frases de `dosificacion` y `precauciones` que nombran la comida (ayunas, comidas, alimentos, desayuno, estómago vacío, con leche…), descartando las de lactancia, dieta ("alimentos ricos en potasio") y análisis ("glucosa en ayunas"); si no hay ninguna, `sin_informacion`. Si una frase elegida también trae una dosis, el agente no la menciona (regla del prompt). Con ese filtro, **282 de las 2.647 sustancias** dicen algo sobre la comida; en una muestra de 45 frases revisada a mano, los únicos falsos positivos fueron un análisis en ayunas (ya excluido) y el ayuno previo a un contraste intravenoso (que P-12 descarta para productos no inyectables) |
| P-11 *(29/11)* | `con_comida` suma el valor **`no_indicado`**, que pasa a ser el predeterminado: así se distingue "el médico no dijo nada" de "el médico indicó que da igual" (`indistinto`) | Si el esquema lo indica (con, sin, indistinto o en las indicaciones), manda el esquema. Si es `no_indicado`, el agente consulta `como_tomarlo`. El formulario del médico muestra "No indicado" como primera opción. Ejemplos E5 a E7 |
| P-12 *(29/11)* | `como_tomarlo` suma las **instrucciones de administración** (tragar entero, no partir ni masticar, con agua, disolver, agitar, debajo de la lengua, postura, sitio de inyección) y la **presentación** del producto (comprimido, cápsula, líquido para tomar, gotas, inyectable, de uso en la piel…, con particularidades como masticable o de liberación prolongada) | La presentación sale de `productos` (nombre, presentación, composición y descripción, con sus abreviaturas: "Comp. Rec.", "Susp.", "Jer. Prell."), sin cantidades ni dosis; se reconoce en **7.571 de 8.349 productos** (91 %). Si el producto no es inyectable, se descartan las frases que solo hablan de vías inyectables (diluciones IV, infusión). Con todo, **339 sustancias** tienen `como_tomarlo` (421 frases). Un producto puede tener varias formas: el agente se guía por la unidad de la dosis del esquema o pregunta |
| P-14 *(01/12)* | **`crear_recordatorio` (T2) se posterga** hasta que exista la exportación `.ics` (C5 de PENDIENTES_MVP). Sale del system prompt y de los ejemplos para que el agente no prometa algo que no puede hacer | System prompt v2.3: si piden una alarma o un recordatorio, el agente dice que todavía no puede y cuenta la próxima toma o consulta del esquema. Ejemplo E3 reemplazado. P-8 (reposición) queda en suspenso. Para recuperarla, volver a la sección `<recordatorios>` de la v2.2 |
| P-13 *(29/11)* | Si el prospecto da una indicación para un **caso puntual** (una enfermedad, una edad, otra forma o vía), el agente lo aclara y sugiere confirmarlo con el médico | Regla del system prompt (v2.2) y ejemplo E8 (metoclopramida: adultos, reflujo y niños) |

**Revisión del system prompt v1 → v2 (R-1 a R-11, aceptadas por Verónica):** sin dosis del prospecto (también en dosis olvidadas); `verificar_medicamento_externo` para lo que no está en el esquema, sin decir nunca "es seguro"; sección `<recordatorios>` con reposición, preguntando proactivamente cuántas dosis le quedan si una medicación no tiene recordatorio (una vez por conversación); 107 o 911; frecuencias solo si el prospecto las da; "no figura en el prospecto" en vez de "probablemente no estén relacionados"; ejemplo de sildenafil reemplazado; español rioplatense con vos. `paciente_ejemplos.md` queda con 4 ejemplos de uso de herramientas.

## 6. Preguntas abiertas

- **P-1 · Trato:** el borrador usa **usted**. ¿Usted, tú o vos?
- **P-2 · Modelo:** ¿cuál usamos para el agente? ¿El mismo en desarrollo y en la evaluación final, o uno más barato mientras se itera? (Sugerencia: el modelo queda configurable y se elige midiendo calidad y costo, que además es lo que pide la consigna.)
- **P-3 · Topes de gasto:** ¿cuánto por integrante y por día? (ej. US$1) ¿Y por conversación?
- **P-4 · Dosificación del prospecto:** la sección `como_tomarlo` trae la dosis *general* del prospecto, que puede no coincidir con la que indicó el médico. ¿La exponemos (con la regla "lo del médico manda", como está en el borrador) o la sacamos para no confundir?
- **P-5 · Medicamentos que no están en el esquema** ("¿puedo tomar un ibuprofeno?"): con el prospecto como única fuente, hoy el agente deriva al médico. ¿Agregamos T3 para que avise si hay una interacción documentada con lo que ya toma? Es el caso del semáforo del PLAN (M6) y es útil, pero sin severidad (H-07) solo puede decir "hay una interacción documentada, consulte".
- **P-6 · Registrar tomas por chat** ("ya me tomé la de las 8"): ¿lo hace el agente (T4) o solo la agenda con ☑?
- **P-7 · Emergencias:** el borrador deriva al 107 / 911 ante síntomas de alarma, aunque eso no salga del prospecto. ¿Está bien esa excepción? ¿La lista de síntomas de alarma la valida el médico del grupo (sesión M0)?
- **P-8 · Recordatorios:** ¿alcanza con .ics de tomas y de la próxima consulta, o también recordatorios libres ("recordame comprar Sintrom el viernes")?
- **P-9 · Ejemplos:** ¿qué casos faltan o sobran? ¿Los rehacemos con textos literales de la base en vez de abreviados?
