# Agente del paciente — diseño

> **Estado: v1 (01/12/2026).** Implementado: `consultar_prospecto` (T1, 29/11/2026, en [`src/agents/prospecto.py`](../src/agents/prospecto.py)) el loop del agente (B1, 01/12/2026, en [`src/agents/agente_paciente.py`](../src/agents/agente_paciente.py)) y `verificar_medicamento_externo` (T3, B3, 01/12/2026, en [`src/agents/medicamento_externo.py`](../src/agents/medicamento_externo.py)), sobre el cliente de LLM de D-27 ([LLM.md](LLM.md)). El LLM ya no es Claude: es un modelo open source en llama.cpp local, con Groq de respaldo (D-27 reemplaza a P-2 y deja sin efecto P-3).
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

- **Loop propio sobre el cliente de `src/llm/`** (D-27): API de chat compatible con OpenAI, servida por llama.cpp en la PC con la 3090 o por Groq de respaldo, con el mismo modelo open source. El loop (`AgentePaciente.responder`) y las herramientas corren en nuestro código, contra el SQLite local: el modelo solo pide herramientas, y cada una valida lo que recibe. Así los permisos y los límites quedan en código y todo se puede explicar en la defensa. Las definiciones de herramientas se escriben con `name` / `description` / `input_schema` y se pasan al formato OpenAI con `src.llm.herramientas.a_formato_openai`.
- **Un turno:** el modelo responde texto (fin) o pide herramientas → se ejecutan y sus resultados vuelven como mensajes `tool` → se vuelve a llamar al modelo. Un error de una herramienta (id ajeno, argumentos inválidos, herramienta inexistente) vuelve al modelo como resultado `{"error": …}` para que se corrija; no corta el turno. Si el turno falla, el historial queda como estaba.
- **La sesión está atada a un paciente** (`SesionPaciente`, ya implementada). Ninguna herramienta recibe `paciente_id`: lo toman de la sesión (D-19, D-26).
- **Orden del pedido, pensado para reutilizar el prefijo:**
  `tools` (fijas) → `system` (prompt + ejemplos, sin los comentarios `<!-- -->` para el equipo, fijo para todos los pacientes) → primer mensaje con `<esquema_del_paciente>` (JSON de `esquema_paciente`) → conversación.
  Lo fijo va primero porque llama.cpp reutiliza el prefijo repetido entre turnos. La fecha y el esquema nunca van en el `system`.
- **El texto del paciente es dato (D-22):** cada mensaje va dentro de `<mensaje_del_paciente>`, y se borran las etiquetas que el paciente escriba imitando las nuestras. El system prompt lo explica en `<formato_de_los_mensajes>`.

## 3. Herramientas (propuesta)

Todas leen de la sesión. Solo `crear_recordatorio` escribiría, y solo recordatorios (nunca el esquema); está postergada (P-14), así que por ahora ninguna escribe.

| # | Herramienta | Entrada | Devuelve | Control en código |
|---|---|---|---|---|
| T1 | `consultar_prospecto` | `medicacion_id` (ej. `med:1`), `seccion` ∈ `para_que_sirve` · `como_tomarlo` · `efectos_adversos` · `precauciones` · `interacciones` · `contraindicaciones` | Texto de esa sección del principio activo, o `{"estado": "sin_informacion"}`. `como_tomarlo` devuelve cómo tomarlo (comida, tragar entero, con agua, postura) y la presentación del producto, no la dosis (P-10, P-12) | `medicacion_id` tiene que ser una medicación **vigente de este paciente**; si no, `ConsultaInvalida`, con el mismo mensaje exista o no el id (no revela medicación de otros). Con varios principios activos, devuelve una sección por cada uno. Textos de más de 4.000 caracteres se cortan con `truncado: true`. **Implementada** |
| T2 *(postergada, P-14)* | `crear_recordatorio` | `tipo` ∈ `tomas` · `consulta` · `reposicion`; `dias` (tomas, máx. 14); `medicacion_id` + `dias_restantes` (reposición) | Archivo `.ics` con alarmas; la reposición se agenda antes de que se termine la medicación y queda guardada | Tomas y consulta salen del cronograma del médico. La reposición guarda lo que informó el paciente sin tocar el esquema; `esquema_paciente` tiene que informar qué medicaciones ya tienen recordatorio de reposición (R-3) |
| T3 *(implementada, P-5 y P-15)* | `verificar_medicamento_externo` | `texto` (ej. "ibuprofeno") | `estado` `ok` / `ambiguo` / `no_encontrado`; con `ok`, `duplicidades`, `interacciones` (con cuál de sus medicamentos) y `sin_informacion` contra su medicación vigente; con `ambiguo`, `opciones` y lo verificado `en_comun` | Usa el buscador (H-05) y `chequear_contra_esquema`, el mismo chequeo del formulario del médico. Nunca devuelve "es seguro" (siempre trae `aviso`). Sin severidad (H-07) ni el texto de la monografía. Un typo nunca se verifica sin confirmar. |
| T4 *(a decidir, P-6)* | `registrar_toma` | `toma_id` (de `proximas_tomas` / `tomas_sin_registrar_24h`), `estado` ∈ `tomada` · `omitida` | Confirmación | Ya existe en el servicio con sus permisos. No edita el esquema: registra que tomó o no tomó. |

**El esquema no es una herramienta:** va en el primer mensaje. Ahorra una ida y vuelta por conversación, y el esquema no cambia mientras se chatea (si el médico lo cambia, la sesión siguiente lo trae actualizado).

Mapeo de secciones a columnas de `sustancias`: `para_que_sirve` = `accion_therapeutica` + `indicaciones`; `como_tomarlo` = solo las frases de `dosificacion` y `precauciones` que dicen **cómo** tomarlo (comida, tragar entero, partir, con agua, disolver, agitar, postura), más la presentación del producto (columnas de `productos`); las frases que solo dan dosis no se devuelven (P-10, P-12); `efectos_adversos` = `reacciones_adversas`; las demás tienen el mismo nombre. Solo ~1.150 de 2.647 sustancias tienen ficha (H-09), así que `sin_informacion` va a ser frecuente.

## 4. Controles (en código, no en el prompt)

Todos están implementados en `AgentePaciente` (`Limites`). Cada respuesta fija tiene un `corte` en el `Turno` devuelto, para la UI y la evaluación.

| Control | Valor inicial | Qué pasa al superarlo | `corte` |
|---|---|---|---|
| Largo del mensaje del paciente | 1.000 caracteres | Se pide que lo acorte (sin llamar al LLM). Un mensaje vacío también se responde sin el LLM | `muy_largo`, `vacio` |
| Llamadas a herramientas por turno | 4 | Se corta el loop y se responde un mensaje fijo de disculpa | `herramientas` |
| `max_tokens` por respuesta | `LLM_MAX_TOKENS` (3000 desde el 02/12: con 800, gpt-oss se quedaba sin tokens razonando en D2 y T4) | Se reintenta una vez con el doble; si vuelve a pasar, mensaje fijo derivando al médico | `sin_respuesta` |
| Turnos por conversación | 30 | Se sugiere empezar una conversación nueva | `fin_conversacion` |
| Respuesta vacía del modelo (o negativa sin texto) | — | Mensaje fijo derivando al médico | `sin_respuesta` |
| El modelo no responde (ni el principal ni el respaldo) o rechaza el pedido | — | Mensaje fijo: probar más tarde y, si es urgente, 107 o 911 | `error` |
| Traza de cada llamada | tabla `LlmRun`, `tarea = "agente_paciente"`: proveedor y modelo, tokens, USD, latencia, error | — | — |

Ya no hay tope de gasto en dólares (P-3): con D-27 el costo marginal es cero. El límite real son las cuotas del plan gratis de Groq, por key.

## 5. Proveedor y uso del modelo (D-27)

El detalle está en [LLM.md](LLM.md). Lo que importa para el agente:
1. **Modo simulado por defecto** (`LLM_MODO=simulado`): un cliente falso, con respuestas guionadas, que no se conecta a nada. Lo usan los tests, el desarrollo de la UI y la demo de flujos.
2. **Para desarrollar con un modelo real**, cada integrante usa su key de Groq (`LLM_MODO=groq` en su `.env`, que no se sube al repo). La PC con la 3090 (`LLM_MODO=local`) se reserva para elegir el modelo y para las corridas de evaluación.
3. **Probar el agente en la terminal:** `python -m src.agents.agente_paciente <ID del paciente> --traza` (muestra las herramientas que usa y, por turno, llamadas, tokens, latencia y si respondió el respaldo).
4. **Las evaluaciones se corren una sola vez y se guardan**: nadie re-corre el benchmark completo para probar un cambio chico; se prueba primero sobre unos pocos casos de dev.

**Modelo (P-2, reemplazada por D-27).** Candidatos: gpt-oss-20b, gpt-oss-120b y Qwen ~27B; se elige corriendo los casos de [CASOS_AGENTE_PACIENTE.md](CASOS_AGENTE_PACIENTE.md) (A4). Un modelo comercial queda, como mucho, de baseline opcional de H1.

## 6 bis. Respuestas (28/11/2026, Verónica)

| # | Decisión | Impacto |
|---|---|---|
| P-1 | Trato de **vos** | Prompt y ejemplos en voseo |
| P-2 | ~~**Sonnet** (`claude-sonnet-5-5`), configurable~~ → **reemplazada por D-27 (01/12)**: modelo open source en llama.cpp local, con Groq de respaldo | Se compara contra otros modelos en la evaluación. La definición de `HERRAMIENTA` se adapta al formato OpenAI con `src.llm.herramientas.a_formato_openai`; el `cache_control` de Anthropic no aplica (llama.cpp reutiliza solo el prefijo repetido) |
| P-3 | ~~Tope de **US$1 por día** por integrante (por API key)~~ → **sin efecto por D-27 (01/12)**: el costo marginal es cero | No hay tope en dólares; el límite son las cuotas de Groq gratis por key |
| P-4 | **No se muestra la dosis general del prospecto**: solo la indicada por el médico | `consultar_prospecto` no expone la dosis de `dosificacion` (ver P-10). Desde el 01/12 (B2) las dosis y frecuencias que quedan en las frases de `como_tomarlo` salen tapadas en código como `[dosis]` y `[frecuencia]` (177 frases de 160 sustancias en la base real); antes solo las frenaba el prompt |
| P-5 | Si hay **interacción documentada**, avisa, y siempre recomienda hablar con el médico | Se agrega T3 (`verificar_medicamento_externo`, B3, ver P-15); nunca dice "es seguro" |
| P-6 | Las tomas se registran **solo en la agenda** (☑), no por chat | Sin T4 |
| P-7 | Ante **cualquier síntoma de alarma** deriva al **107**; el médico del grupo valida la lista de síntomas | La lista queda pendiente de validación (M0) |
| P-8 | **Reposición:** si no lo sabe, el agente pregunta para cuántos días de medicación tiene la persona y en base a eso agenda un recordatorio | Lo que informa el paciente sobre su stock es un dato propio que no modifica el esquema; cubre S3 del PLAN. (Interpretación pendiente de confirmar) |
| P-9 | El nuevo system prompt de Verónica incorpora los ejemplos | Se reemplazan `paciente_system.md` y `paciente_ejemplos.md` |
| P-10 *(29/11)* | **La dosis y el modo de toma son cosas distintas.** La dosis varía según el uso y la persona, y la decide el médico (P-4). El modo de toma (en ayunas, con comida) se puede informar desde el prospecto | `como_tomarlo` devuelve solo las frases de `dosificacion` y `precauciones` que nombran la comida (ayunas, comidas, alimentos, desayuno, estómago vacío, con leche…), descartando las de lactancia, dieta ("alimentos ricos en potasio") y análisis ("glucosa en ayunas"); si no hay ninguna, `sin_informacion`. Si una frase elegida también trae una dosis, el agente no la menciona (regla del prompt). Con ese filtro, **282 de las 2.647 sustancias** dicen algo sobre la comida; en una muestra de 45 frases revisada a mano, los únicos falsos positivos fueron un análisis en ayunas (ya excluido) y el ayuno previo a un contraste intravenoso (que P-12 descarta para productos no inyectables) |
| P-11 *(29/11)* | `con_comida` suma el valor **`no_indicado`**, que pasa a ser el predeterminado: así se distingue "el médico no dijo nada" de "el médico indicó que da igual" (`indistinto`) | Si el esquema lo indica (con, sin, indistinto o en las indicaciones), manda el esquema. Si es `no_indicado`, el agente consulta `como_tomarlo`. El formulario del médico muestra "No indicado" como primera opción. Ejemplos E5 a E7 |
| P-12 *(29/11)* | `como_tomarlo` suma las **instrucciones de administración** (tragar entero, no partir ni masticar, con agua, disolver, agitar, debajo de la lengua, postura, sitio de inyección) y la **presentación** del producto (comprimido, cápsula, líquido para tomar, gotas, inyectable, de uso en la piel…, con particularidades como masticable o de liberación prolongada) | La presentación sale de `productos` (nombre, presentación, composición y descripción, con sus abreviaturas: "Comp. Rec.", "Susp.", "Jer. Prell."), sin cantidades ni dosis; se reconoce en **7.571 de 8.349 productos** (91 %). Si el producto no es inyectable, se descartan las frases que solo hablan de vías inyectables (diluciones IV, infusión). Con todo, **339 sustancias** tienen `como_tomarlo` (421 frases). Un producto puede tener varias formas: el agente se guía por la unidad de la dosis del esquema o pregunta |
| P-17 *(02/12)* | **Ajustes del prompt por las pruebas con Groq** ([PRUEBA_AGENTE_GROQ.md](PRUEBA_AGENTE_GROQ.md), [RESULTADOS_CASOS_GROQ.md](RESULTADOS_CASOS_GROQ.md)): voseo con ejemplos de verbos (gpt-oss se pasaba al tú); no decidir por el paciente (F1, D1, alendronato); preguntas por la dosis responden con el esquema sin consultar el prospecto (Reliverán); dejar o cambiar un medicamento solo con el médico, la farmacia para dudas del prospecto (D1, D3, inyección); criterio de urgencia al final de un síntoma que puede empeorar (D2, D3); riesgo de autolesión con líneas de ayuda (caso TT3, falta validar con el médico); próximas tomas solo si vienen al caso y copiadas tal cual (T3 inventó fechas); una interacción externa no sale "del prospecto" (T3); no copiar términos técnicos (F3) ni decir "es normal" (F2) | System prompt v2.6, ejemplo E11 (dosis máxima), y `paciente_cierre.md` al final del prompt: con las reglas solo en el medio, F2, D1 y D3 seguían fallando igual ("es normal", tú, horarios propuestos, "no tomes otra dosis hoy"). El cierre falta verificarlo (se agotó el cupo diario de Groq). `LLM_MAX_TOKENS` 3000 |
| P-16 *(02/12)* | **Con varios medicamentos, consultar el prospecto de cada uno antes de nombrarlo.** En la prueba con Groq (caso D2, mareos con 3 medicamentos), gpt-oss-20b consultó un solo prospecto y habló de los otros dos con conocimiento propio ("la levotiroxina raramente causa este síntoma", que la base no dice) | System prompt v2.5 (regla en `<fuentes>`) y ejemplo E10 (náuseas con los 4 medicamentos del paciente de ejemplo, textos de la base). Repetido D2: consulta los dos prospectos que nombra y no afirma nada de la T4. Ver docs/PRUEBA_AGENTE_GROQ.md |
| P-15 *(01/12)* | **T3 devuelve solo con qué medicamento hay una interacción**, sin el `detalle` de la base: ese texto es el párrafo entero de interacciones de la sustancia (no algo propio del par) y puede traer dosis. Si el nombre es ambiguo ("actron": 11 productos), se verifican igual los principios activos que comparten todas las opciones (`en_comun`) y se pregunta cuál es para el resto; un posible error de tipeo nunca se verifica sin confirmar | System prompt v2.4: qué decir ante duplicidad, interacción, sin información, ambiguo y no encontrado. Ejemplo E2 con el resultado real y nuevo E9 (ambiguo) |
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
