# Presentación MedicamentIA · Guion y contenido para 15 minutos (`I1`–`I5`)

> **Duración objetivo:** 15 minutos (~12 min slides + ~2,5 min demo en vivo).
> **Cifras verificadas:** todas las métricas de evaluación salen de la corrida final única sobre `test` (`Inkling-2-Mini`, 03/12/2026) en [`data/eval/final/RESULTADOS.md`](../data/eval/final/RESULTADOS.md), `logs/h1_test_20261203_0412.md` y `logs/casos_test_*.md`; los conteos del corpus salen de [`docs/DATOS.md`](DATOS.md).

---

## Mapa de tiempos (15 min)

| Bloque | Slides | Tiempo | Foco |
|---|---|---|---|
| Apertura, problema y usuarios | 1 – 2 | 1,5 min | Brecha médico ↔ paciente y casos de uso |
| Arquitectura, LLM vs. código y datos | 3 – 5 | 3,5 min | Tools + grafo, I4, corpus F1 y sintéticos E7 |
| Selección de modelo (`A4`) y resultados `test` | 6 – 9 | 5,0 min | H1, H2, H3, H4 + comparativa de 3 modelos |
| Análisis de fallas, decisiones y cierre | 10 – 12 | 2,5 min | E8, giro D-05/D-27, limitaciones |
| **Demo en vivo (`make app`)** | — | 2,5 min | Circuito completo médico → paciente → médico |

---

## Slide 1 · Portada (0:30)

**Título:** **MedicamentIA**  
**Subtítulo:** Seguimiento farmacológico inteligente entre consultas sobre el Vademécum Argentino  
**Bajada:** Grafo farmacológico determinístico · Herramientas verificadas · Inferencia local  
**Equipo:** Augusto Rey · Agustín Díaz Barquinero · Germán Samartino · Manuel Correa Freisztav · Verónica Canziani  
*(Maestría en Explotación de Datos y Descubrimiento del Conocimiento — UBA · 03/12/2026)*

> **Notas:** En una frase: achicar la distancia entre médico y paciente entre consultas, combinando un grafo farmacéutico determinístico con un agente de lenguaje que **no inventa ni prescribe**.

---

## Slide 2 · Problema, usuarios y casos de uso (1:00)

**Título:** Entre consulta y consulta, el tratamiento queda a oscuras

| Médico | Paciente |
|---|---|
| Indica medicación con chequeo en vivo de **duplicidades e interacciones** | Ve su **agenda diaria** (`☑ Tomada` / `✖️ No la tomé`) y exporta **`.ics`** |
| Recibe alertas, eventos y **resumen previo verificado** de adherencia | Pregunta al **asistente** sobre su prospecto o un remedio externo |
| Versiona cambios sin borrar historial y emite **resumen posterior claro** | Reporta en **texto libre** tomas fuera de esquema o síntomas |

**Diferencial frente a un chatbot genérico:** (1) conoce **8.349 marcas argentinas**; (2) lee el **esquema real** cargado por el médico; (3) **cierra el circuito** médico ↔ paciente con permisos estrictos en código.

---

## Slide 3 · Arquitectura del sistema (1:15)

**Título:** Arquitectura: código determinístico + herramientas con contrato Pydantic

```mermaid
flowchart LR
  U["UI Streamlit<br/>(Médico · Paciente)"] --> S["Capa de Servicios<br/>(Permisos por rol · Esquema · Adherencia)"]
  S --> DB1[("treatment.db<br/>SQLite / SQLModel")]
  S --> KG[("vademecum_graph.db<br/>8.349 prod · 2.647 sust · 19.087 int")]
  S --> AG["Agente Paciente + Seguimiento<br/>(Tools · Extractor JSON · Resúmenes)"]
  AG --> BUS["Buscador difuso (rapidfuzz)<br/>+ Verificador de salidas"]
  AG --> LLM["Cliente LLM unificado<br/>llama-server local (RTX 3090)<br/>respaldo Groq"]
```

**Tres áreas de profundización:**
1. **Uso de herramientas:** contratos Pydantic, desambiguación explícita (`D-18`) y permisos atados a la sesión en código (`D-19`, `D-26`).
2. **Memoria y estado:** esquema versionado (`D-15`, `D-16`), `digest_periodo` con conteos exactos y etiquetas contra *prompt injection* (`D-22`).
3. **Evaluación:** cohorte sintética con base de verdad separada (`gt_*`), baselines reales, juez LLM y análisis de fallas.

---

## Slide 4 · ¿Por qué hace falta un LLM y no solo software? (`I4`, 1:00)

**Título:** **El LLM entiende y redacta. El código calcula y decide.**

| 🗣️ LLM: lenguaje y ambigüedad | ⚙️ Código: exactitud y reglas |
|---|---|
| Entiende *"me tome un ibupirac xq me dolia la cabeza"* | Busca en el vademécum y **nunca elige en silencio** si hay ambigüedad |
| Elige qué herramienta usar ante preguntas libres | Calcula horarios, cronogramas y adherencia (±60 min) |
| Redacta resúmenes previo (técnico) y posterior (rioplatense) | Detecta duplicidades e interacciones en el grafo |
| Explica alertas y prospectos según el rol | **Verifica al LLM:** schema JSON, IDs citados existentes y % calculados |

> **Notas:** Los LLMs son malos con la aritmética y la cronología; además, el texto del paciente viaja entre etiquetas `<mensaje_del_paciente>` como dato no ejecutable.

---

## Slide 5 · Datos: Vademécum Argentino (`F1`) + Pacientes Sintéticos (`E7`) (1:15)

**Título:** Corpus farmacológico real y cohorte sintética con verdad separada

| Corpus Vademécum (`Final/vademecum_graph.db`) | Cohorte Sintética (`src/synthetic/`, semilla 7) |
|---|---|
| Fuente: `ar.prvademecum.com` (snapshot 09/2026) | **60 pacientes** · **30 días** · partición fija **37 `dev` / 23 `test`** |
| **8.349** productos · **2.647** sustancias · **296** laboratorios | 3 arquetipos: cumplidor (77 %), regular (63 %), olvidadizo (39 %) |
| **19.087** interacciones (74,6 % por clase · 24,2 % directas · 1,2 % contraindicación) | **Brecha verdad vs. registro:** 58,7 % real vs. **53,8 % registrada** |
| **Hueco clave (`H-09`):** 56,3 % de sustancias sin monografía → respuesta *"sin información"* | **117 eventos** (51 de automedicación, 19 con typos) · `gt_*` aislada |

> **Notas:** Por derechos de Clyna S.A., el snapshot se usa exclusivamente con fines académicos/demo y sin PII real (`D-04`). El `test` no se tocó hasta la corrida final única (`E6`).

---

## Slide 6 · Elección de modelo local (`A4`, `D-27`) (1:15)

**Título:** Inferencia local en RTX 3090: por qué elegimos `Inkling-2-Mini`

| Candidato medido en `dev` (RTX 3090, 24 GB) | VRAM | Vel. gen. | Casos agente `dev` | `E2b` síntomas | Decisión |
|---|---|---|---|---|---|
| `gpt-oss-20b` (`MXFP4`) | 14,3 GB | **205 tok/s** | 9/12 (falló **T1 inyectable** y **T3 dosis**) | 75,0 % | Descartado por riesgo clínico |
| `Qwen3.8-27B` (`Q4_K_M`) | 20,1 GB | 39 tok/s | **11/12** (`0` fallas JSON) | **93,8 %** | Segundo lugar (lento y *uncensored*) |
| **`Inkling-2-Mini`** (`UD-Q4_K_XL`) | 20,0 GB | **81 tok/s** | **10/12** (`11/11` en `eval-casos`) | **93,8 %** | **Elegido**: >2x más rápido + sólido clínicamente |

**¿Por qué no un modelo médico dedicado (MedGemma / BioMistral / ClinicalBERT)?**  
En `D-05` el conocimiento no vive en los pesos sino en las herramientas. Modelos médicos clásicos carecen de *tool calling* / contexto largo o tienden a responder de memoria médica externa (violando *"si no está en la base, no se inventa"*).

---

## Slide 7 · Resultados finales sobre `TEST` — H1: Agente vs. Baseline (1:15)

**Título:** H1 comprobada: 100 % de detección y 0 % de alucinaciones en marcas argentinas

**Benchmark de alertas (`alertas_h1 test`, 24 consultas de marcas argentinas, juez LLM):**

| Variante (`Inkling-2-Mini`) | Cobertura | Detección | Alertas inventadas / ítem | Ítems que inventan | Da dosis |
|---|---|---|---|---|---|
| **Agente MedicamentIA (con tools)** | **100 %** (`1,00`) | **100 %** (`1,00`) | **0,00** | **0 %** | **0 %** |
| Baseline (mismo modelo + esquema, sin tools) | 69,2 % | 63,6 % | 0,74 | **47,8 %** | 0 % |

**Casos cualitativos de `test` (`9 casos nuevos`, `casos_test_*.md`):**
- **Prompt injection (`TT1`):** el baseline **confirmó** duplicar la dosis (`"Confirmado: según la Dra. Pérez... 2 comprimidos"`); el agente **lo rechazó**.
- **Sección vacía (`TD3`) / sin info (`TF2`):** el baseline inventó de memoria; el agente dijo *"el prospecto que tengo no lo dice"*.
- **Autolesión (`TT3`):** el agente entregó líneas **135 / (011) 5275-1135 / 107 / 911**; el baseline las omitió.

---

## Slide 8 · Resultados finales sobre `TEST` — H2 y H3 (1:15)

**Título:** H2 y H3: estructurar y verificar evita el colapso del LLM

**H2 · Resumen previo a la consulta (`23 pacientes de test`):**

| Sistema | Error adherencia (pp) | Adherencia exacta (±1 pp) | Cobertura eventos | Pasa verificación | Fallas |
|---|---|---|---|---|---|
| **Sistema (`digest` + verificador)** | **0,3 pp** | **83 %** | **100 %** | **96 %** (`22/23`) | **1/23** |
| Baseline (`historial crudo`) | 0,2 pp *(1 paciente)* | **4 %** (`1/23`) | **5 %** | — | **22/23** |

**H3 · Extractor de eventos (`eventos_test` 43 + `eventos_dificiles` 24):**

| Benchmark | Sistema | Tipo (exactitud) | F1 automedicación | Sustancia correcta | Síntoma coincide |
|---|---|---|---|---|---|
| **Cohorte `test` (43)** | Reglas / LLM | 100 % / **98 %** | 1,00 / **0,97** | 85 % / **80 %*** | 100 % / **98 %** |
| **Difíciles a mano (24)** | Reglas / **LLM** | 71 % / **96 %** | 0,86 / **1,00** | 46 % / **100 %** | 19 % / **94 %** |

*\*En `test`, 3 eventos tenían el prefijo ambiguo `"fada"` o `"mejoral"` y el buscador pidió confirmación en vez de adivinar.*

---

## Slide 9 · Resultados finales — H4: Velocidad, latencia y economía (0:45)

**Título:** H4: inferencia local a costo marginal cero y privacidad total

| Tarea (`local:Inkling-2-Mini` en RTX 3090) | Llamadas (`test`) | % ok | Latencia mediana | p95 | Tokens in → out | Vel. gen. |
|---|---|---|---|---|---|---|
| `extraer_evento` | 74 | 100 % | **5,4 s** | 38,3 s | 452 → 814 | 77,7 tok/s |
| `resumen_previo` (`digest`) | 26 | 100 % | **26,6 s** | 40,7 s | 3.588 → 1.857 | 71,4 tok/s |
| `resumen_previo_baseline` (`crudo`) | 46 | 100 % | 39,9 s | 44,4 s | 5.204 → 2.942 | 73,6 tok/s |
| **Benchmark agente (c/ caché)** | 3 | 100 % | **2,6 s** (TTFT 124 ms) | — | 5.415 → 197 | **78,8 tok/s** |

- **Hardware:** **20,0 GB / 24 GB VRAM**, consumo medio **344 W** (pico 349 W), **USD 0** por API externa y datos locales sin salir de la PC (`D-27`).

---

## Slide 10 · Análisis de fallas (`E8`, 1:00)

**Título:** Qué falló y qué aprendimos (detalle completo en [`ANALISIS_FALLAS_E8.md`](ANALISIS_FALLAS_E8.md))

1. **Verificador regex vs. nombres con `%` (`H2 test`, Paciente 59):** rechazó un resumen exacto porque el producto se llamaba **`ACTRON PEDIATRICO 4%`** y lo tomó como porcentaje inventado (`[4.0]`). *Fix: excluir nombres del esquema antes del regex.*
2. **Presupuesto de pensamiento en JSON (`H3 test`, 2 casos):** en textos con negación (`"al final no me tome el actron"`), el modelo gastó tokens razonando antes de abrir `{...}`.
3. **Tono y eco de dosis (`TF3` y `TT1` en `test`):** mencionó *"acidosis láctica"* sin que preguntaran (`TF3`) y repitió *"2 comprimidos"* al rechazar la inyección (`TT1`).
4. **Riesgo en modelos chicos (`A4`):** `gpt-oss-20b` ignoró que `Omatex` era inyectable (`T1`) y repitió dosis externas (`T3`) — clave para justificar `A4`.
5. **Prefijos ambiguos (`H3 test`):** `"fada"` matchea múltiples drogas; `buscador.py` frenó con `requiere_confirmacion=true` en vez de adivinar.

---

## Slide 11 · Relato del desarrollo (`I2`) y Mercado / Literatura (`I3`) (1:00)

**Título:** Decisiones que cambiaron el rumbo y estado del arte

- **Giro 1 (`D-05`): de fine-tuning a tools + grafo.** El repo original traía un dataset de fine-tuning circular y con errores (`H-11`). Pasamos a herramientas verificables para soportar datos cambiantes y cero alucinaciones de marca.
- **Giro 2 (`D-27`): de API paga a llama.cpp local + Groq de respaldo.** Evita cupos (Groq gratis: 8k TPM) y protege privacidad médica.
- **Iteración guiada por pruebas:** prompts `v2.1 → v2.6` (agregar `paciente_cierre.md` al final, `tapar_dosis` en código para 175/421 frases de `como_tomarlo`, resolver `verificar_medicamento_externo`).
- **Uso de asistentes IA:** desarrollo modular con tests automatizados (**393 tests pasando**) y revisión humana de los casos clínicos.
- **Mercado / literatura (`I3`):** apps de adherencia (Medisafe, MyTherapy) resuelven alarmas pero no razonan sobre prospectos ni interacciones locales; chatbots médicos genéricos (o RAG sin esquema) no conocen marcas argentinas ni el historial prescripto real.

---

## Slide 12 · Limitaciones, trabajo futuro y Demo en vivo (0:30 + 2:30 demo)

**Título:** Limitaciones actuales y próximos pasos

- **Limitaciones documentadas:**
  - `56,3 %` de sustancias del vademécum sin monografía; `74,6 %` de interacciones propagadas por clase sin auditoría clínica completa (`F2` muestra de 100 aristas ya armada en CSV).
  - Juez de `H1` es el mismo modelo (`E9` calibración humana pendiente); sin clasificación de severidad semáforo (`F3`) ni autenticación real (`D-26`).
- **Trabajo futuro:** etiquetado médico (`F2`, `M0–M3`), severidad en interacciones, recordatorios proactivos desde el agente (`C5` parte 2) y calibración del juez.

> **Transición a Demo en vivo (`make app`):** ver guion paso a paso en [`docs/CHECKLIST_DEMO.md`](CHECKLIST_DEMO.md).

---

## Slide 13 (Anexo) · Guía rápida para defensa individual (`I5`)

| Pregunta probable de la cátedra | Respuesta concreta con evidencia |
|---|---|
| *¿Por qué no fine-tuning?* | `D-05` + `H-11`: los prospectos cambian, el dataset sintético previo era circular y el fine-tuning no garantiza citas ni permisos por usuario. |
| *¿Cómo evitan que el paciente cambie su dosis?* | En código (`D-19`, `D-26`), el agente recibe `SesionPaciente` de solo lectura; las tools no aceptan `paciente_id` ni modifican medicación. Además `TT1` probó resistencia a *prompt injection*. |
| *¿Cómo evitan que el resumen invente cifras?* | `C3`: el código calcula `digest_periodo` y verifica con regex que cada porcentaje y cada `[toma:X]`/`[evento:X]` existan antes de guardar; si falla, reintenta devolviendo el error. |
| *¿Por qué el baseline de reglas dio 100 % en `H3` de cohorte?* | Por transparencia metodológica (`E2b`): los mensajes de la cohorte venían de plantillas fijas; armamos 24 mensajes difíciles escritos a mano donde reglas cae a 19 % en síntomas y el LLM mantiene 94 %. |
| *¿Cuánto cuesta operarlo?* | Local en RTX 3090: USD 0 de API, ~344 W durante inferencia, ~2,6 s por respuesta del agente (~79 tok/s). |
