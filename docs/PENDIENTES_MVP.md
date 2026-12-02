# Pendientes hasta el MVP y reparto del trabajo

> **Estado al 01/12/2026** sobre `main` (`27b80b7`, con el PR 6) más la rama `feat/cliente-llm` (cliente de LLM y decisión D-27). Presentación: **jueves 3/12**.
> Fuentes: [PLAN.md](PLAN.md) §3, §5, §6, §9 y §12 · [HALLAZGOS.md](HALLAZGOS.md) · [MODELO_DATOS.md](MODELO_DATOS.md) §9 · [AGENTE_PACIENTE.md](AGENTE_PACIENTE.md) · [CASOS_AGENTE_PACIENTE.md](CASOS_AGENTE_PACIENTE.md) ("Para decidir").
> El reparto es una **propuesta**: cada uno puede cambiar tareas, pero que cada ID tenga un solo responsable.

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
| Cliente de LLM: simulado, llama.cpp local, Groq de respaldo, trazas en `LlmRun` | `src/llm/` (rama `feat/cliente-llm`) |

**Lo que falta en una frase:** el LLM todavía no hace nada en el sistema (no hay loop del agente, ni extractor, ni resúmenes), falta la agenda y el panel del médico, y no hay ninguna evaluación corrida.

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
| A1 | Subir la rama `feat/cliente-llm`, abrir el PR y mergearlo | D-27 | MVP | — | P3 (PR) · P1 (merge) |
| A2 | Levantar `llama-server` en la 3090 y dar acceso al grupo por Tailscale | D-27 | MVP | A1 | P1 |
| A3 | Una key de Groq por integrante, en su `.env` (para desarrollar sin depender de la PC) | D-27 | MVP | — | Todos |
| A4 | Elegir el modelo: correr los casos del agente con los candidatos (gpt-oss-20b, gpt-oss-120b, Qwen ~27B) | D-27, PLAN §12 | MVP | A2, B1, B5 | P1 (corre) · P2 (criterios) |
| A5 | Medir velocidad (tokens/s), tiempo hasta el primer token y consumo de cada candidato | H4, consigna "economía" | MVP | A2 | P1 |

### B. Agente del paciente (M7, M12)

| ID | Tarea | Origen | Prioridad | Depende de | Resp. |
|---|---|---|---|---|---|
| B1 | Loop del agente: llamar al modelo, ejecutar tools, devolver resultados; límites de AGENTE_PACIENTE §4 (4 tools por turno, largo del mensaje, turnos); el texto del paciente va marcado como dato (D-22) · **Hecho (01/12)**: `src/agents/agente_paciente.py` (`AgentePaciente`, CLI `python -m src.agents.agente_paciente <ID> --traza`), rama `feat/b1-loop-agente-paciente`. T3 (B3) se suma como una `Herramienta` más | M7, M12 | MVP | A1 | P2 |
| B2 | Tapar las dosis en el código de `como_tomarlo` (hoy 145 de 339 textos traen una dosis y solo las frena el prompt) · **Hecho (01/12)**: `tapar_dosis` reemplaza cantidades y frecuencias por `[dosis]` y `[frecuencia]` (eran 175 de 421 frases), rama `feat/b2-dosis-como-tomarlo` | P-4, problema detectado | MVP | — | P2 |
| B3 | Tool T3 `verificar_medicamento_externo` (buscador + `chequear_contra_esquema`), que el prompt ya nombra · **Hecho (01/12)**: `src/agents/medicamento_externo.py`, sumada al loop. Devuelve duplicidades, interacciones (sin severidad ni monografía) y sin información; si el nombre es ambiguo, pregunta cuál y verifica lo que comparten todas las opciones (P-15). Prompt v2.4, E2 y E9. Rama `feat/b3-verificar-medicamento-externo` | P-5, M6 | MVP | — | P2 |
| B4 | Sacar `crear_recordatorio` del prompt y de los ejemplos hasta que exista el `.ics` · **Hecho (01/12)**: prompt v2.3 y E3 sin la herramienta; si piden una alarma, el agente dice que todavía no puede (P-14), rama `feat/b4-sin-crear-recordatorio` | Problema detectado | MVP | — | P2 |
| B5 | Pasar los casos a JSONL con esquema cargable, script que corra el agente y el baseline sin tools, chequeos automáticos; escribir 6 a 10 casos más para **test** · **Hecho (02/12)**, salvo el baseline: `data/casos_agente_paciente/` (12 casos dev, con T4 nuevo; 9 de test), `src/eval/casos_paciente.py` (carga con Pydantic, alta del paciente con el esquema, chequeos automáticos y CLI `python -m src.eval.casos_paciente dev`). Falta correr el mismo modelo sin herramientas (va con E3). Rama `feat/b5-casos-agente-paciente` | CASOS "Para decidir" 4, PLAN §5 | MVP | B1 | P2 (casos) · P3 (script) |
| B6 | Chat del paciente en la UI (sobre la vista "Paciente: mi tratamiento") | M7 | MVP | B1 | P4 |
| B7 | Pasar las decisiones P-1 a P-13 a PLAN §11 | Prolijidad | Si llegamos | — | P2 |

### C. Seguimiento del tratamiento (M3, M4, M5, M9, M10)

| ID | Tarea | Origen | Prioridad | Depende de | Resp. |
|---|---|---|---|---|---|
| C1 | Agenda del paciente con ☑ (usa `service.registrar_toma`). Hoy no hay dónde registrar tomas, y P-6 dice que se registran solo ahí | M3, P-6 | MVP | — | P4 |
| C2 | Panel del médico: adherencia (global, por franja, por medicamento), eventos y alertas, a partir de `digest_periodo` | M5, PLAN §2 | MVP | — | P4 |
| C3 | Resumen previo a la consulta con el LLM sobre `digest_periodo`, guardado en `Resumen` con sus `hechos_fuente` | M9 | MVP | A1 | P3 |
| C4 | Resumen posterior a la consulta para el paciente, sobre `diff_medicacion` | M10 | Si llegamos | C3 | P3 |
| C5 | **Recordatorios (tarea libre, para quien tenga tiempo):** (1) exportación `.ics` de las tomas y de la próxima consulta desde la agenda; (2) la herramienta T2 `crear_recordatorio` del agente (diseño en AGENTE_PACIENTE §3 y P-8): agregarla como una `Herramienta` en `src/agents/agente_paciente.py`, volver a poner la sección `<recordatorios>` del prompt v2.2 y el ejemplo E3 original (historia de git), y sacar el aviso de P-14 | M4, MODELO_DATOS §9, P-14 | Si llegamos | C1 | Libre |
| C6 | Control del máximo diario de las tomas a demanda | MODELO_DATOS §9 | Próximo paso | — | — |
| C7 | Pautas semanales y mensuales (risedronato, alendronato, metotrexato) | CASOS "Para decidir" 2 | Próximo paso | — | — |

### D. Eventos que cuenta el paciente (M8)

| ID | Tarea | Origen | Prioridad | Depende de | Resp. |
|---|---|---|---|---|---|
| D1 | Extractor: texto libre → evento estructurado (tipo, medicamento resuelto con el buscador, síntoma), validado con Pydantic | M8, H3 | MVP | A1 | P3 |
| D2 | En la UI, "Agregar algo que tomé" → extractor → chequeo contra el esquema → alerta | M8, S2 | Si llegamos | D1, C1 | P4 |

### E. Evaluación (25 % de la nota)

| ID | Tarea | Origen | Prioridad | Depende de | Resp. |
|---|---|---|---|---|---|
| E1 | Generar la cohorte sintética fija (semilla registrada) y balancear la tasa de interacciones | PLAN §5.3, MODELO_DATOS §10 | MVP | — | P3 |
| E2 | H3: precisión, recall y F1 del extractor contra `gt_evento`; baseline: el mismo modelo sin schema | H3 | MVP | D1, E1 | P3 |
| E3 | H1: agente contra el mismo modelo sin tools, en los casos y en consultas con marcas argentinas; cobertura y alucinación · **Armado (02/12)**: benchmark de alertas con marcas (dev 12, test 24; respuesta correcta de la base), baseline sin tools (`src/eval/baseline.py`), juez LLM y métricas (`src/eval/alertas_h1.py`); casos de dev con `--variante baseline`. Ver [EVAL_H1.md](EVAL_H1.md). **Falta la corrida completa** (≈ 350.000 tokens: 3090 o dos días de Groq). Rama `feat/e3-h1-agente-vs-baseline` | H1 | MVP | B5 | P2 · P3 |
| E4 | H2: hechos cubiertos e inventados del resumen previo, contra un LLM con el historial crudo | H2 | MVP | C3, E1 | P3 |
| E5 | H4: costo y latencia por tarea, local contra Groq con el mismo modelo, desde `LlmRun` | H4, D-27 | MVP | A5 | P1 |
| E6 | Corrida final **sobre test**, una sola vez, con el código congelado | PLAN §5 | MVP | E2 a E5 | P1 |
| E7 | Reportar la evaluación del generador (`validacion.py`: validez, diversidad, brecha de adherencia) | Consigna "datos sintéticos" | MVP | E1 | P3 |
| E8 | Análisis de fallas: 10 a 15 errores comentados | Consigna 25 % | MVP | E6 | Todos |
| E9 | Juez LLM calibrado contra personas (L5) | PLAN §6 | Próximo paso | — | — |

### F. Datos y grafo (hallazgos abiertos)

| ID | Tarea | Origen | Prioridad | Depende de | Resp. |
|---|---|---|---|---|---|
| F1 | Ficha de datos `docs/DATOS.md`: fuente, fecha de extracción, términos de uso, volúmenes, cobertura (H-09) | H-03 (crítico) | MVP | — | P4 |
| F2 | Precisión de las interacciones: muestra de 100 aristas revisada a mano (L2) | H-06 | Si llegamos | — | P1 |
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
| H2 | Makefile (`setup`, `test`, `app`, `eval`) | H-10 | MVP | — | P3 |
| H3 | Docker / `docker compose` (app + llama.cpp) | H-10 | Si llegamos | H2 | P1 |
| H4 | Cada uno sube lo suyo por PR con su usuario (historia de git distribuida) | H-04 | MVP | — | Todos |

### I. Presentación

| ID | Tarea | Origen | Prioridad | Depende de | Resp. |
|---|---|---|---|---|---|
| I1 | Presentación de 15 min con lo que pide la consigna: problema y usuarios, casos de uso, hipótesis y resultados, arquitectura con diagrama, áreas de profundización, evaluación sobre test, costos, limitaciones y próximos pasos | Consigna | MVP | E6 | P4 coordina; cada uno sus slides |
| I2 | Relato del desarrollo: bloqueos, qué no funcionó, decisiones que cambiaron el rumbo (D-05, D-27, P-2), cómo usamos asistentes de IA | Consigna | MVP | — | Todos |
| I3 | Revisión breve de mercado y literatura | Consigna | MVP | — | P4 |
| I4 | "Qué hace el LLM y qué no" (PLAN §4) en una slide | D-06 | MVP | — | P3 |
| I5 | Ensayo general y preparación de la defensa individual (cada uno tiene que poder explicar todo el sistema) | Consigna | MVP | I1 | Todos |
| I6 | PRD o informe escrito | D-08 | Si llegamos | — | — |

**Áreas de profundización** para contar en la presentación: uso de herramientas (tools con contratos y permisos en código), memoria y estado (esquema persistente y resúmenes) y evaluación (benchmark propio con pacientes sintéticos). Con E5 se suma una cuarta casi sin costo: **inferencia local con modelos abiertos comparada contra una API**, con el mismo modelo.

## 4. Reparto por persona (4 personas, propuesta)

| Persona | Foco | Tareas MVP | Si llegamos |
|---|---|---|---|
| **P1** (PC con GPU) | Infraestructura, modelo y corridas | A1 (merge), A2, A4, A5, E5, E6 | F2, H3 |
| **P2** | Agente del paciente | B1, B2, B3, B4, B5 (casos), E3 | B7, G1 |
| **P3** | LLM de seguimiento y evaluación | A1 (PR), B5 (script), C3, D1, E1, E2, E4, E7, H2, I4 | C4 |
| **P4** | Interfaz, datos y presentación | B6, C1, C2, F1, H1, I1 (coordina), I3 | C5, D2, G2 |

Todos: A3, E8, H4, I2, I5.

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
