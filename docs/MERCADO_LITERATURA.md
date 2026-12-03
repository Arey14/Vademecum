# Revisión de antecedentes — Mercado y literatura

> **Alcance y limitaciones.** Revisión breve (diciembre 2026). Fuentes: sitios oficiales de los productos, abstracts públicos y búsqueda asistida por modelo. No es revisión sistemática; los papers se citan por su abstract. Los resultados numéricos de la literatura corresponden a benchmarks propios de cada trabajo y **no son directamente comparables** con nuestras métricas (ver §3).

---

## 1. Revisión de mercado

### 1.1 Alternativas actuales


| Alternativa                                                                    | Qué resuelve                                                                                                                                                                              | Usuario                                       | Datos / LLM                                               | Gap vs MedicamentIA                                                                                                                                                                                                                                |
| ------------------------------------------------------------------------------ | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------- | --------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Medisafe** (medisafe.com)                                                    | Recordatorio de tomas, chequeo de interacciones (solo EE.UU.), agenda médica, seguimiento de salud. IA JITI™ para predecir no-adherencia; agente de voz VIA para onboarding y soporte.    | Paciente (B2C global)                         | Corpus propio; LLM propietario                            | Sin vademécum argentino. Sin esquema del paciente cargado por un médico. Sin circuito médico ↔ paciente ni permisos por rol. No disponible en LATAM de forma gratuita desde 2026.                                                                  |
| **SeguiMed** (seguimed.app)                                                    | Recordatorio de tomas, vademécum AR, métricas de adherencia y reporte para el médico. Opera en Argentina y 10 países LATAM.                                                               | Paciente (B2C, AR + LATAM)                    | Vademécum AR; sin LLM                                     | La carga la hace el **paciente** (sin indicación médica estructurada). Sin semáforo de interacciones, sin agente, sin resúmenes LLM.                                                                                                               |
| **Qida** (quarksdata.com/qida)                                                 | El médico escanea la receta, Qida detecta medicamento/dosis/horario y el médico **valida** antes de que el paciente reciba el plan. Recordatorios, búsqueda de farmacias, asistente Vita. | Médico y paciente (LATAM)                     | OCR de receta + catálogo; sin LLM de agente               | El más parecido en concepto médico→paciente de LATAM. Sin LLM/agente sobre el esquema, sin análisis de interacciones, sin seguimiento de eventos ni resúmenes.                                                                                     |
| **PR Vademécum Argentina** (ar.prvademecum.com / app)                          | Consulta de prospectos, principios activos, laboratorios, interacciones e índice farmacológico de medicamentos comercializados en Argentina.                                              | Profesional de la salud (referencia estática) | Corpus AR, Clyna S.A.; sin LLM                            | Es la **fuente de datos** de MedicamentIA, no un agente. No trabaja sobre el esquema de un paciente concreto ni hace seguimiento ni resúmenes.                                                                                                     |
| **LLM genérico** (ChatGPT, Gemini, Claude usados para consultas de medicación) | Respuestas en lenguaje natural a preguntas farmacológicas generales.                                                                                                                      | Paciente o profesional (uso informal)         | Preentrenamiento general; sin tools ni corpus actualizado | Fallas documentadas en DDIs, advertencias de seguridad y alucinaciones; no recomendado para uso autónomo en tareas clínicas (ver §2). Sin corpus AR verificado. Sin herramientas con permisos ni esquema del paciente.                             |
| **TxAgent / Dr.Copilot** (sistemas académicos con RAG + tools)                 | Razonamiento farmacológico (interacciones, contraindicaciones, decisiones terapéuticas) con retrieval sobre corpus biomédico y function calling.                                          | Profesional / investigación                   | FDA global, Open Targets, guías clínicas; LLM + tools     | Corpus FDA/global (sin marcas argentinas ni prospecto local). Sin esquema del paciente cargado por el médico. Sin seguimiento de adherencia, eventos ni resúmenes médico/paciente. Orientado a decisión clínica, no a seguimiento entre consultas. |
| **Mismo modelo sin tools** *(baseline de evaluación, no producto)*             | LLM zero-shot sin herramientas, con el mismo prompt base que el agente.                                                                                                                   | —                                             | Igual que el agente, sin tools T1–T3                      | Punto de comparación para H1 (cobertura de alertas y alucinación). No es un producto de mercado; es la condición de control.                                                                                                                       |




### 1.2 Diferenciación de MedicamentIA

MedicamentIA combina tres componentes que no coexisten en ninguna de las alternativas anteriores:

1. **Corpus argentino verificado.** El grafo farmacológico (8.349 productos, 2.648 sustancias) se construyó sobre PR Vademécum AR y permite resolver marcas locales con sus nombres coloquiales o con errores de tipeo, algo que los LLMs genéricos resuelven mal ([`docs/DATOS.md`](DATOS.md), H1).
2. **Esquema real del paciente, cargado por su médico.** Las herramientas T1–T3 del agente trabajan sobre la prescripción vigente; los permisos se aplican en código (el LLM no puede modificar ni inventar indicaciones médicas). Las apps de adherencia no tienen este nivel de integración médico–paciente.
3. **Circuito cerrado médico ↔ paciente.** El sistema conecta la indicación médica con la agenda de tomas, el registro de eventos, el semáforo de interacciones y los resúmenes previo/posterior a la consulta. Las herramientas de consulta y los agentes farmacológicos académicos se orientan a la decisión clínica puntual, no al seguimiento longitudinal entre consultas.

> El problema ya tiene alternativas parciales; la diferenciación no está en inventar una función nueva sino en integrar corpus local + esquema del paciente + circuito de seguimiento en un solo sistema con permisos por rol.

---



## 2. Revisión de literatura



### 2.1 Referencias


| Referencia                                                                                                                                                                                                  | Tarea                                                                        | Método                                                                                                              | Métrica                                                                                      | Resultado (abstract)                                                                                                                                                                     | Relación con MedicamentIA                                                                                                                                                                                                                         |
| ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Liao et al. (2024).** *Tool Calling: Enhancing Medication Consultation via RAG LLMs.* arXiv:2404.17897                                                                                                    | QA multi-ronda de consulta farmacológica con retrieval                       | Distill-Retrieve-Read con tool calling vs Retrieve-Read baseline                                                    | Evidence retrieval accuracy (MedicineQA, 300 pares)                                          | Tool calling supera al baseline Retrieve-Read en accuracy de recuperación de evidencia                                                                                                   | Fundamento del enfoque H1: el agente con tools supera al mismo modelo sin tools para preguntas sobre medicamentos. Nuestra evaluación replica la comparación agente vs. mismo LLM zero-shot sobre marcas argentinas.                              |
| **Xiong et al. (EMNLP 2025).** *MedHallu: A Comprehensive Benchmark for Detecting Medical Hallucinations in LLMs.* DOI:10.18653/v1/2025.emnlp-main.143                                                      | Detección de alucinaciones médicas en LLMs                                   | Benchmark con 10.000 pares QA de PubMedQA; alucinaciones generadas sistemáticamente                                 | F1 de detección (binaria: hallucinated / correct)                                            | Mejor modelo: F1 = 0.625 en categoría "hard"; todos los LLMs evaluados (GPT-4o, Llama-3.1, UltraMedical) muestran dificultad con alucinaciones semánticamente cercanas al texto correcto | Marco de referencia para nuestra métrica de "alertas inventadas" (H1): el problema de alucinación en dominio médico es conocido; lo abordamos con verificación por tools (cada alerta debe estar respaldada por una tool, no solo por el prompt). |
| **Schütte et al. (PMC 2026).** *A multi-agent GraphRAG framework for pharmacotherapy safety verification.* PMC13553227                                                                                      | Verificación de seguridad farmacoterapéutica con grafo de conocimiento + LLM | GraphRAG (extracción con workflow Extractor–Critic + re-ranking semántico + traversal de grafo) vs RAG convencional | Accuracy médica en 30 preguntas clínicas; F1 estricto en extracción sobre 12 casos benchmark | GraphRAG: accuracy 0.545 vs RAG 0.443 (diferencia 0.102, p = 0.04). Extracción: recall +0.172 (p < 0.001)                                                                                | Valida nuestra elección de grafo farmacológico sobre RAG plano para interacciones y contraindicaciones. Nuestro sistema usa SQLite + NetworkX en lugar de Neo4j, con retrieval determinístico en T1–T2 y semántico en T3.                         |
| **Lim et al. (PLOS Digital Health, 2025).** *AI-based chatbots to enhance medication adherence in non-communicable chronic diseases: Systematic review and meta-analysis.* DOI:10.1371/journal.pdig.0001507 | Efectividad de apps/chatbots con IA para adherencia a medicación             | Meta-análisis de 6 RCTs (2017–2025)                                                                                 | Standardized Mean Difference (SMD) vs cuidado estándar                                       | SMD = 0.69 (efecto moderado); mayor efecto en apps que combinan recordatorios + educación + Q&A en tiempo real                                                                           | Referencia para la motivación del módulo de adherencia (M3/M5): el seguimiento activo con feedback mejora la adherencia. MedicamentIA extiende este modelo agregando el esquema médico real y el semáforo de interacciones.                       |




### 2.2 Relación con nuestras métricas (H1–H4)

Los benchmarks de la literatura (MedQA, MedicineQA, MedHallu, etc.) **no son directamente comparables** con los nuestros porque:

- Nuestro corpus es AR (marcas locales, no FDA/PubMed); las marcas coloquiales o mal escritas son el caso de prueba específico de H1.
- Nuestra cohorte (60 pacientes sintéticos, semilla 7) trabaja sobre esquemas reales prescritos, no sobre preguntas de conocimiento general.
- Medimos **cobertura y alucinación** de alertas de interacción respaldadas por herramientas, no accuracy de respuesta general.

La literatura aporta **referencia conceptual**: confirma que tool calling mejora la recuperación (Liao, 2024), que la alucinación médica es un problema sistemático que justifica verificación por herramientas (Xiong, 2025), que el grafo supera al RAG plano para seguridad farmacológica (Schütte, 2026) y que las intervenciones digitales con IA mejoran la adherencia (Lim, 2025).

---



## 3. Comparación con nuestro sistema


| Aspecto                     | Mercado / literatura típica                          | MedicamentIA                                                          |
| --------------------------- | ---------------------------------------------------- | --------------------------------------------------------------------- |
| Corpus de medicamentos      | Global (FDA, PubMed) o genérico (ChatGPT)            | **AR** (PR Vademécum, 8.349 productos)                                |
| Esquema del paciente        | No (consulta puntual)                                | **Sí**, cargado por el médico con permisos por rol                    |
| Interacciones en grafo      | Algunos (TxAgent, GraphRAG) con corpus FDA           | **Sí**, sobre vademécum AR con evidence en español                    |
| Seguimiento entre consultas | No (Medisafe: agenda sin médico; LLM: sin historial) | **Sí**: adherencia, eventos, semáforo, resúmenes                      |
| Evaluación reproducible     | Benchmarks públicos (MedQA, MedicineQA)              | **Cohorte sintética propia** (60 pacientes, semilla 7, dev/test fija) |


---



