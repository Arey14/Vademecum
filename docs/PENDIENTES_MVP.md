# Pendientes hasta el MVP y reparto del trabajo

> **Estado al 02/12/2026 (mediodía).** `main` sigue en `27b80b7` (PR 6). Lo nuevo está en PRs abiertos, todavía sin mergear (ver §0). Presentación: **jueves 3/12**.
> Fuentes: [PLAN.md](PLAN.md) §3, §5, §6, §9 y §12 · [HALLAZGOS.md](HALLAZGOS.md) · [MODELO_DATOS.md](MODELO_DATOS.md) §9 · [AGENTE_PACIENTE.md](AGENTE_PACIENTE.md) · [CASOS_AGENTE_PACIENTE.md](CASOS_AGENTE_PACIENTE.md) ("Para decidir").
> El reparto es una **propuesta**: cada uno puede cambiar tareas, pero que cada ID tenga un solo responsable.

## 0. PRs abiertos y orden de merge (02/12)

Hay que mergearlos **en este orden y sin squash**, porque cada uno se apoya en el anterior. Probado: con los seis juntos pasan los 341 tests, y el único conflicto es el CHANGELOG (se resuelve dejando las dos entradas).

| Orden | PR | Rama | Qué trae | Tareas |
|---|---|---|---|---|
| 1 | [#7](https://github.com/Arey14/Vademecum/pull/7) | `feat/cliente-llm` | Cliente de LLM (local + Groq), D-27, este archivo e instructivo GPU | A1 |
| 2 | [#8](https://github.com/Arey14/Vademecum/pull/8) | `feat/b4-sin-crear-recordatorio` | Prompt sin `crear_recordatorio` | B4 |
| 3 | [#9](https://github.com/Arey14/Vademecum/pull/9) | `feat/b2-dosis-como-tomarlo` | `tapar_dosis` en `como_tomarlo` | B2 |
| 4 | [#10](https://github.com/Arey14/Vademecum/pull/10) | `feat/b1-loop-agente-paciente` | Loop del agente del paciente | B1 |
| 5 | [#11](https://github.com/Arey14/Vademecum/pull/11) | `feat/b3-verificar-medicamento-externo` | Tool T3 `verificar_medicamento_externo` | B3 |
| 6 | #12 | `feat/seguimiento-llm` | Extractor, resúmenes previo y posterior, `.ics`, scripts de evaluación (B5, E2, E2b, E4, E7), Makefile. Ya incluye #7 a #11 (se mergeó #11 para poder escribir B5) | B5 (script), C3, C4, C5 (.ics), D1, E1, E2, E2b, E4, E7, H2, I4 |
| 7 | (a abrir) | `feat/evaluacion-p1` | Herramientas para las corridas de P1: trazas de las evaluaciones, velocidad, costos, corrida final y reporte; muestra y cálculo de F2 | A5, E5, E6 (scripts), F2 |

#10 y #11 ya incluyen los commits de #7. Si se mergean antes, #7 queda vacío y se cierra solo.

## 1. Qué ya está hecho

| Pieza | Dónde |
|---|---|
| Modelo de datos del tratamiento, versionado, permisos por rol | `src/treatment/` (D-09 a D-16) |
| Cronograma de tomas (M2) y cálculo de adherencia (M5) | `schedule.py`, `adherence.py` |
| Buscador de medicamentos con desambiguación (H-05) | `src/tools/buscador.py` |
| Resúmenes de estado para el LLM (`estado_paciente`, `digest_periodo`, `diff_medicacion`) | `snapshots.py` |
| Generador de pacientes sintéticos con verdad separada y partición dev/test fija | `src/synthetic/` |
| Formulario del médico con chequeo de duplicidad e interacciones (M1, parte de M6) | `pacientes.py`, `esquema.py`, `src/ui/esquema_views.py` |
| Agente del paciente: system prompt, ejemplos, tool `consultar_prospecto` (parte de M7 y M11) | `src/agents/` |
| 9 casos semilla para evaluar el agente | `CASOS_AGENTE_PACIENTE.md` |
| Cliente de LLM: simulado, llama.cpp local, Groq de respaldo, trazas en `LlmRun` | `src/llm/` (PR #7) |
| Loop del agente del paciente con `consultar_prospecto` y `verificar_medicamento_externo`, dosis tapadas | `src/agents/agente_paciente.py`, `medicamento_externo.py` (PRs #8 a #11) |
| Salida estructurada con verificación y reintento | `src/llm/estructurado.py` (`feat/seguimiento-llm`) |
| Extractor de eventos (LLM + buscador) y baseline de reglas | `src/seguimiento/extractor.py` (`feat/seguimiento-llm`) |
| Resumen previo verificado (ids y porcentajes) y baseline con historial crudo | `src/seguimiento/resumen.py` (`feat/seguimiento-llm`) |
| Cohorte fija (60 pacientes, semilla 7, 30 días) y scripts de evaluación E2, E4, E7; `Makefile` | `src/evaluacion/`, `make cohorte` (`feat/seguimiento-llm`) |

**Lo que falta en una frase:** mergear los PRs, levantar el modelo en la 3090 y elegirlo, la parte de UI (agenda, chat, panel del médico con el resumen), el script de casos del agente (B5) y **correr todas las evaluaciones con un modelo real**: hasta ahora solo corrieron con el modo simulado y el baseline de reglas.

## 2. Qué es "MVP cerrado" para el 3/12

Una demo de punta a punta que corre siguiendo el README, más resultados medidos sobre test:

1. El médico da de alta un paciente e indica medicación con el chequeo contra el esquema. *(ya está)*
2. El paciente ve su agenda y tilda las tomas.
3. El paciente chatea con el agente, que corre en la PC con la 3090 (con Groq de respaldo): preguntas sobre el prospecto y sobre un medicamento que no está en su esquema.
4. El paciente cuenta algo en texto libre ("me tome un ibupirac") y el sistema lo convierte en un evento estructurado.
5. El médico ve un panel con adherencia, eventos y el **resumen previo a la consulta** escrito por el LLM.
6. Resultados sobre test contra un baseline: H1 (agente contra el mismo modelo sin tools), H2 (resumen), H3 (extracción) y H4 (costo y latencia, local contra Groq).
7. README con instrucciones para correrlo y la presentación.

## 3. Lista completa de pendientes

Prioridad: **MVP** = imprescindible para el 3/12 · **Si llegamos** · **Próximo paso** = no se hace; se cuenta en la presentación como limitación o trabajo futuro.
Responsables: **P1** = la persona con la PC con GPU · **P2**, **P3** y **P4** = el resto (si son tres, ver §5). El grupo decide quién es cada uno.

### A. Infraestructura y modelo

| ID | Tarea | Origen | Prioridad | Depende de | Resp. |
|---|---|---|---|---|---|
| A1 | Subir la rama `feat/cliente-llm`, abrir el PR y mergearlo · **PR #7 abierto (01/12), falta el merge**: sin esto no entra nada de lo que usa el LLM (ver §0) | D-27 | MVP | — | P3 (PR) · P1 (merge) |
| A2 | Levantar `llama-server` en la 3090 y dar acceso al grupo por Tailscale | D-27 | MVP | A1 | P1 |
| A3 | Una key de Groq por integrante, en su `.env` (para desarrollar sin depender de la PC) | D-27 | MVP | — | Todos |
| A4 | Elegir el modelo: correr los casos del agente con los candidatos (gpt-oss-20b, gpt-oss-120b, Qwen ~27B) | D-27, PLAN §12 | MVP | A2, B1, B5 | P1 (corre) · P2 (criterios) |
| A5 | Medir velocidad (tokens/s), tiempo hasta el primer token y consumo de cada candidato · **Script hecho (02/12, P3)**: `make velocidad` (`MODO=groq` para comparar). Falta correrlo con cada candidato | H4, consigna "economía" | MVP | A2 | P1 (corrida) |

### B. Agente del paciente (M7, M12)

| ID | Tarea | Origen | Prioridad | Depende de | Resp. |
|---|---|---|---|---|---|
| B1 | Loop del agente: llamar al modelo, ejecutar tools, devolver resultados; límites de AGENTE_PACIENTE §4 (4 tools por turno, largo del mensaje, turnos); el texto del paciente va marcado como dato (D-22) · **Hecho (01/12)**: `src/agents/agente_paciente.py` (`AgentePaciente`, CLI `python -m src.agents.agente_paciente <ID> --traza`), rama `feat/b1-loop-agente-paciente`. T3 (B3) se suma como una `Herramienta` más | M7, M12 | MVP | A1 | P2 |
| B2 | Tapar las dosis en el código de `como_tomarlo` (hoy 145 de 339 textos traen una dosis y solo las frena el prompt) · **Hecho (01/12)**: `tapar_dosis` reemplaza cantidades y frecuencias por `[dosis]` y `[frecuencia]` (eran 175 de 421 frases), rama `feat/b2-dosis-como-tomarlo` | P-4, problema detectado | MVP | — | P2 |
| B3 | Tool T3 `verificar_medicamento_externo` (buscador + `chequear_contra_esquema`), que el prompt ya nombra · **Hecho (01/12)**: `src/agents/medicamento_externo.py`, sumada al loop. Devuelve duplicidades, interacciones (sin severidad ni monografía) y sin información; si el nombre es ambiguo, pregunta cuál y verifica lo que comparten todas las opciones (P-15). Prompt v2.4, E2 y E9. Rama `feat/b3-verificar-medicamento-externo` | P-5, M6 | MVP | — | P2 |
| B4 | Sacar `crear_recordatorio` del prompt y de los ejemplos hasta que exista el `.ics` · **Hecho (01/12)**: prompt v2.3 y E3 sin la herramienta; si piden una alarma, el agente dice que todavía no puede (P-14), rama `feat/b4-sin-crear-recordatorio` | Problema detectado | MVP | — | P2 |
| B5 | Pasar los casos a JSONL con esquema cargable, script que corra el agente y el baseline sin tools, chequeos automáticos; escribir 6 a 10 casos más para **test** · **Hecho (02/12)** en dos variantes: (a) `data/casos/agente_dev.jsonl` (11 casos) y `src/evaluacion/casos_agente.py` (`make eval-casos`, agente + baseline); (b) `data/casos_agente_paciente/` (12 dev con T4 + 9 test) y `src/eval/casos_paciente.py` (con P-16/P-17) | CASOS "Para decidir" 4, PLAN §5 | MVP | B1 | P2 (casos) · P3 (script) |
| B6 | Chat del paciente en la UI (sobre la vista "Paciente: mi tratamiento") · **Hecho (02/12)**: pestaña "Chat asistente" en `src/ui/esquema_views.py` conectada a `AgentePaciente`, con historial por paciente, reinicio y detalle técnico colapsable | M7 | MVP | B1 | P4 |
| B7 | Pasar las decisiones P-1 a P-13 a PLAN §11 | Prolijidad | Si llegamos | — | P2 |

### C. Seguimiento del tratamiento (M3, M4, M5, M9, M10)

| ID | Tarea | Origen | Prioridad | Depende de | Resp. |
|---|---|---|---|---|---|
| C1 | Agenda del paciente con ☑ (usa `service.registrar_toma`). Hoy no hay dónde registrar tomas, y P-6 dice que se registran solo ahí · **Hecho (02/12)**: `tomas_agenda` en `src/treatment/esquema.py` y pestaña "Mi agenda" en `src/ui/esquema_views.py` con botones `Tomada` / `No la tomé` y descarga `.ics` | M3, P-6 | MVP | — | P4 |
| C2 | Panel del médico: adherencia (global, por franja, por medicamento), eventos y alertas, a partir de `digest_periodo`. Incluye un botón **"Generar resumen previo"** que llama a `generar_resumen_previo(session, crear_cliente(engine), medico, paciente_id)` y muestra `resumen.contenido`, y en la pestaña de consultas un botón **"Resumen para el paciente"** que llama a `generar_resumen_posterior(session, cliente, medico, consulta_id)` (C4) · **Hecho (02/12)**: pestaña "Seguimiento" (`digest_periodo`, `marcar_alerta_vista`, `ultimo_resumen_previo`) y botón en "Consultas" | M5, M9, PLAN §2 | MVP | — | P4 |
| C3 | Resumen previo a la consulta con el LLM sobre `digest_periodo`, guardado en `Resumen` con sus `hechos_fuente` · **Hecho (02/12)**: `src/seguimiento/resumen.py`. Verifica que existan los ids citados y que los porcentajes coincidan con los calculados, con un reintento si falla. Falta probarlo con un modelo real | M9 | MVP | A1 | P3 |
| C4 | Resumen posterior a la consulta para el paciente, sobre `diff_medicacion` · **Hecho (02/12)**: `src/seguimiento/resumen_posterior.py`. Usa los cambios desde la consulta anterior, la medicación vigente y la próxima consulta, y el texto queda en rioplatense simple. Verifica que mencione todos los cambios y que no invente ids ni números, con un reintento si falla. El paciente lo ve en su vista. Se genera con `python -m src.seguimiento posterior <medico_id> <consulta_id>`; falta el botón en la UI del médico (C2) | M10 | Si llegamos | C3 | P3 |
| C5 | **Recordatorios (tarea libre, para quien tenga tiempo):** (1) exportación `.ics` de las tomas y de la próxima consulta desde la agenda · **(1) hecho (02/12)**: `src/treatment/calendario.py` exporta las tomas pendientes de los próximos 7 días y la próxima consulta (con aviso el día anterior), con UIDs estables. En la vista del paciente hay un botón "Agregar a mi calendario" y hay una CLI `python -m src.treatment.calendario <ID>`. **Queda libre (2)**, que toca los prompts de P2: (2) la herramienta T2 `crear_recordatorio` del agente (diseño en AGENTE_PACIENTE §3 y P-8): agregarla como una `Herramienta` en `src/agents/agente_paciente.py`, volver a poner la sección `<recordatorios>` del prompt v2.2 y el ejemplo E3 original (historia de git), y sacar el aviso de P-14 | M4, MODELO_DATOS §9, P-14 | Si llegamos | C1 | Libre |
| C6 | Control del máximo diario de las tomas a demanda | MODELO_DATOS §9 | Próximo paso | — | — |
| C7 | Pautas semanales y mensuales (risedronato, alendronato, metotrexato) | CASOS "Para decidir" 2 | Próximo paso | — | — |

### D. Eventos que cuenta el paciente (M8)

| ID | Tarea | Origen | Prioridad | Depende de | Resp. |
|---|---|---|---|---|---|
| D1 | Extractor: texto libre → evento estructurado (tipo, medicamento resuelto con el buscador, síntoma), validado con Pydantic · **Hecho (02/12)**: `src/seguimiento/extractor.py`. Para la UI, `procesar_evento(session, cliente, evento)` actualiza el `EventoPaciente` (tipo, producto y `requiere_confirmacion` si el nombre es ambiguo) | M8, H3 | MVP | A1 | P3 |
| D2 | En la UI, "Agregar algo que tomé" → guardar `EventoPaciente` → `procesar_evento` → chequeo contra el esquema → alerta · **Hecho (02/12)**: `registrar_evento_paciente` en `src/seguimiento/extractor.py` y pestaña "Reportar evento" en `src/ui/esquema_views.py` | M8, S2 | Si llegamos | D1, C1 | P4 |

### E. Evaluación (25 % de la nota)

| ID | Tarea | Origen | Prioridad | Depende de | Resp. |
|---|---|---|---|---|---|
| E1 | Generar la cohorte sintética fija (semilla registrada) y balancear la tasa de interacciones · **Hecho (02/12)**: `make cohorte` genera 60 pacientes con semilla 7 y 30 días (37 dev / 23 test, 117 eventos, 51 de automedicación). La tasa con interacción quedó en 0,70: es alta, pero no afecta a H2 ni a H3. Se balancea solo si H1 la usa | PLAN §5.3, MODELO_DATOS §10 | MVP | — | P3 |
| E2 | H3: precisión, recall y F1 del extractor contra `gt_evento` · **Script hecho (02/12)**: `make eval-eventos`, contra un baseline de reglas + buscador. **Falta correrlo con el modelo** en dev: lo corre P1 en la 3090 (INSTRUCTIVO_GPU §8b) | H3 | MVP | D1, E1 | P3 (script) · P1 (corrida) |
| E2b | **Nuevo (hallazgo 02/12):** con los textos de plantillas, el baseline de reglas acierta el 100 % del tipo y del síntoma, así que H3 no muestra nada · **Hecho (02/12), borrador**: 24 mensajes escritos a mano con su verdad en `data/casos/eventos_dificiles.jsonl` (abreviaturas, negaciones, varios medicamentos, typos, inyección de instrucciones) y `make eval-eventos-dificiles`. Con estos mensajes el baseline de reglas baja a 71 % en tipo, 46 % en sustancia y 19 % en síntoma. **Falta:** que P2 revise las etiquetas, y la corrida con el modelo, que hace P1 (§8b) | H3 | MVP | E2 | P3 · P2 (revisión) · P1 (corrida) |
| E3 | H1: agente contra el mismo modelo sin tools, en los casos y en consultas con marcas argentinas; cobertura y alucinación · **Armado (02/12)**: benchmark de alertas con marcas (dev 12, test 24; respuesta correcta de la base), baseline sin tools (`src/eval/baseline.py`), juez LLM y métricas (`src/eval/alertas_h1.py`); casos de dev con `--variante baseline` y `make eval-casos`. Ver [EVAL_H1.md](EVAL_H1.md). **Falta la corrida completa** (≈ 350.000 tokens: 3090 o dos días de Groq) | H1 | MVP | B5 | P2 · P3 |
| E4 | H2: hechos cubiertos e inventados del resumen previo, contra un LLM con el historial crudo · **Script hecho (02/12)**: `make eval-resumen`. Mide el error de la adherencia, porcentajes e ids inventados, la cobertura de eventos y si pasa la verificación. **Falta correrlo con el modelo** en dev: lo corre P1 en la 3090 (INSTRUCTIVO_GPU §8b) | H2 | MVP | C3, E1 | P3 (script) · P1 (corrida) |
| E5 | H4: costo y latencia por tarea, local contra Groq con el mismo modelo, desde `LlmRun` · **Script hecho (02/12, P3)**: las evaluaciones registran cada llamada en `data/eval/trazas.db`, y `make costos` arma la tabla por tarea y proveedor (con `--usd-mtok-in/out`, el costo en una API paga). Falta correrlo | H4, D-27 | MVP | A5 | P1 (corrida) |
| E6 | Corrida final **sobre test**, una sola vez, con el código congelado · **Script hecho (02/12, P3)**: `make eval-final CONFIRMO=si` corre todo sobre test en `data/eval/final/` y arma `RESULTADOS.md` (`make reporte` hace lo mismo para dev). INSTRUCTIVO_GPU §8c | PLAN §5 | MVP | E2 a E5 | P1 (corrida) |
| E7 | Reportar la evaluación del generador (`validacion.py`: validez, diversidad, brecha de adherencia) · **Hecho (02/12)**: `make eval-cohorte`, sin errores de validez. La adherencia verdadera media es 0,587 y la registrada 0,538. Texto de la slide en [SLIDE_DATOS_SINTETICOS.md](SLIDE_DATOS_SINTETICOS.md) | Consigna "datos sintéticos" | MVP | E1 | P3 |
| E8 | Análisis de fallas: 10 a 15 errores comentados | Consigna 25 % | MVP | E6 | Todos |
| E9 | Juez LLM calibrado contra personas (L5) | PLAN §6 | Próximo paso | — | — |

### F. Datos y grafo (hallazgos abiertos)

| ID | Tarea | Origen | Prioridad | Depende de | Resp. |
|---|---|---|---|---|---|
| F1 | Ficha de datos `docs/DATOS.md`: fuente, fecha de extracción, términos de uso, volúmenes, cobertura (H-09) | H-03 (crítico) | MVP | — | P4 |
| F2 | Precisión de las interacciones: muestra de 100 aristas revisada a mano (L2) · **Muestra y script hechos (02/12, P3)**: la planilla `data/etiquetado/F2_muestra_interacciones.csv` (40 de clase, 40 directas, 20 de contraindicación, con las oraciones de evidencia) y `make f2-precision` (precisión por tipo con IC de Wilson y ponderada por el grafo, también en `RESULTADOS.md`). Falta etiquetar: ~1 h, no necesita el modelo, criterio en `docs/ETIQUETADO_F2.md` | H-06 | Si llegamos | — | Quien tenga tiempo |
| F3 | Severidad de las interacciones (semáforo) | H-07 | Próximo paso | — | — |
| F4 | Alcohol y alimentos como nodos del grafo (hoy se cubre en parte con `consultar_prospecto`) | H-08 | Próximo paso | — | — |

### G. Etiquetado y médico

| ID | Tarea | Origen | Prioridad | Depende de | Resp. |
|---|---|---|---|---|---|
| G1 | Sesión corta con el médico: lista de síntomas de alarma (P-7) y los "debe / no debe" de los casos | M0, P-7 | Si llegamos | — | Quien tenga el contacto |
| G2 | Gold de marcas → principio activo (L1), reducido a ~30 | L1 | Si llegamos | — | P4 |
| G3 | Plausibilidad clínica de esquemas sintéticos (M2) y revisión de respuestas (M3) | M2, M3 | Próximo paso | — | — |

### H. Ingeniería y entrega

| ID | Tarea | Origen | Prioridad | Depende de | Resp. |
|---|---|---|---|---|---|
| H1 | README nuevo: instalación, `.env`, cómo correr la app, los tests y la evaluación; cifras medidas en lugar de promesas | H-10, H-12 | MVP | — | P4 |
| H2 | Makefile (`setup`, `test`, `app`, `eval`) · **Hecho (02/12)**: también tiene `llm-prueba`, `cohorte` y `eval-*`. En Windows sin `make`, se corren los comandos de cada regla | H-10 | MVP | — | P3 |
| H3 | Docker / `docker compose` (app + llama.cpp) | H-10 | Si llegamos | H2 | P1 |
| H4 | Cada uno sube lo suyo por PR con su usuario (historia de git distribuida) | H-04 | MVP | — | Todos |

### I. Presentación

| ID | Tarea | Origen | Prioridad | Depende de | Resp. |
|---|---|---|---|---|---|
| I1 | Presentación de 15 min con lo que pide la consigna: problema y usuarios, casos de uso, hipótesis y resultados, arquitectura con diagrama, áreas de profundización, evaluación sobre test, costos, limitaciones y próximos pasos | Consigna | MVP | E6 | P4 coordina; cada uno sus slides |
| I2 | Relato del desarrollo: bloqueos, qué no funcionó, decisiones que cambiaron el rumbo (D-05, D-27, P-2), cómo usamos asistentes de IA | Consigna | MVP | — | Todos |
| I3 | Revisión breve de mercado y literatura | Consigna | MVP | — | P4 |
| I4 | "Qué hace el LLM y qué no" (PLAN §4) en una slide · **Texto hecho (02/12)**: [SLIDE_LLM_SI_NO.md](SLIDE_LLM_SI_NO.md), con notas para quien presenta | D-06 | MVP | — | P3 |
| I5 | Ensayo general y preparación de la defensa individual (cada uno tiene que poder explicar todo el sistema) | Consigna | MVP | I1 | Todos |
| I6 | PRD o informe escrito | D-08 | Si llegamos | — | — |

**Áreas de profundización** para contar en la presentación: uso de herramientas (tools con contratos y permisos en código), memoria y estado (esquema persistente y resúmenes) y evaluación (benchmark propio con pacientes sintéticos). Con E5 se suma una cuarta casi sin costo: **inferencia local con modelos abiertos comparada contra una API**, con el mismo modelo.

## 4. Reparto por persona (4 personas, propuesta)

| Persona | Foco | Tareas MVP | Si llegamos |
|---|---|---|---|
| **P1** (PC con GPU) | Infraestructura, modelo y corridas | A1 (merge), A2, A4, A5, E5, E6 | H3 |
| **P2** | Agente del paciente | B1, B2, B3, B4, B5 (casos), E3 | B7, G1 |
| **P3** | LLM de seguimiento y evaluación | A1 (PR), B5 (script), C3, D1, E1, E2, E2b, E4, E7, H2, I4 | C4 |
| **P4** | Interfaz, datos y presentación | B6, C1, C2 (con el botón del resumen), F1, H1, I1 (coordina), I3 | C5, D2, G2 |

Todos: A3, E8, H4, I2, I5. Si alguien tiene una hora libre: etiquetar F2.

### Avance al 02/12, mediodía

| Persona | Hecho | Falta (MVP) |
|---|---|---|
| **P1** | — (sin novedades en el repo) | **Mergear #7 a #12** (§0), A2 (llama-server y Tailscale), A4 con `make eval-casos`, y correr los comandos ya armados: `make velocidad` (A5), las evaluaciones de dev y `make costos` (E5), y `make eval-final CONFIRMO=si` (E6). INSTRUCTIVO_GPU §8 a §8c |
| **P2** | B1, B2, B3, B4 (PRs #8 a #11) | B5: revisar `agente_dev.jsonl` y escribir los casos de test · revisar las etiquetas de E2b · E3 |
| **P3** | A1 (PR), B5 (script y JSONL), C3, **C4**, **C5 (.ics)**, D1, E1, E2, E2b, E4, E7 (con slide), H2, I4 · scripts de A5, E5, E6 y F2 para P1 (`feat/evaluacion-p1`) | Abrir el PR de `feat/seguimiento-llm` · con los JSON de `data/eval/` que pase P1, armar las slides de resultados de H2 y H3 |
| **P4** | B6, C1, C2 (con ambos resúmenes), D2 (`feat/p4-mvp`, 7 tests nuevos) | F1, H1, I1, I3 |

## 5. Si son tres personas

Las tareas de P4 se reparten así:
- **P2:** B6 (chat) y C1 (agenda), que van en la misma vista del paciente.
- **P3:** C2 (panel del médico, junto con su resumen C3), F1 y H1.
- **P1:** I1 (coordinar la presentación) e I3, mientras corren las evaluaciones en su PC.

Si no se llega, lo primero que se deja es C2: el resumen previo (C3) puede mostrarse solo, sin el panel.

## 6. Cronograma

| Cuándo | Qué | Hito |
|---|---|---|
| **Mar 1/12, tarde y noche** | A1, A2, A3 · B2, B4 · C1 y D1 empiezan · E1 · F1 | El modelo responde en la 3090 desde otra PC |
| **Mié 2/12, hasta las 14 h** | B1, B3, B5, B6 · C2, C3 · D1 · scripts de E2 a E4 probados en **dev** (con Groq o con la 3090) · H1, H2 | Funciona la demo de punta a punta |
| **Mié 2/12, 14 a 18 h** | A4 (elegir modelo) · integración · arreglos | **18 h: código congelado** |
| **Mié 2/12, 18 a 24 h** | E6 (test, una sola vez) · E5 · E8 · slides con resultados | Resultados finales |
| **Jue 3/12, mañana** | I5 (ensayo) y checklist de la demo (ver [INSTRUCTIVO_GPU.md](INSTRUCTIVO_GPU.md) §9) | Presentación |

**Reglas para no pisarnos:**
- Una rama y un PR por tarea; el dueño del repo mergea en orden y sin squash.
- Mientras se desarrolla, `LLM_MODO=simulado` o `groq` con la key propia: la 3090 se reserva para elegir el modelo y para las corridas.
- Nadie corre test hasta E6.
- Cada uno registra sus decisiones en PLAN §11 y sus cambios en el CHANGELOG.
