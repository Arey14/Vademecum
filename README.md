# 💊 MedicamentIA — vademécum argentino y seguimiento médico–paciente

Trabajo práctico **IA Agéntica (2026)**. El sistema une un **snapshot del [PR Vademécum](https://ar.prvademecum.com)** (`Final/vademecum_graph.db`) con el **tratamiento de cada paciente** (`data/treatment.db`).

- **Médico:** alta de pacientes, indicación de medicación (autocompletado del vademécum; alertas de duplicidad e interacción), consultas, seguimiento de adherencia y resúmenes previo/posterior con LLM.
- **Paciente:** misma aplicación, vista personalizada del esquema con agenda de tomas, descarga de calendario `.ics` y chat con el agente.
- **Agente del paciente** (`src/agents/`): LLM con **herramientas** (T1/T2/T3) que leen el vademécum y el esquema de la sesión; loop con memoria de sesión.
- **Evaluación reproducible** (`src/evaluacion/`): hipótesis H1–H4, cohorte sintética de 60 pacientes, scripts de benchmark y reporte.

**Interfaz:** aplicación Streamlit (`make app`) con cinco modos en el sidebar: flujo **médico–paciente** (indicación, seguimiento, agenda, agente, eventos) y **exploración del grafo** farmacológico (combinaciones, entidades, red de interacciones). Detalle en la sección **Ejecutar la aplicación** (más abajo).

Alcance funcional: **[docs/PLAN.md](docs/PLAN.md)**. Ficha del corpus: **[docs/DATOS.md](docs/DATOS.md)**. Cliente LLM: **[docs/LLM.md](docs/LLM.md)**. Mercado y literatura: **[docs/MERCADO_LITERATURA.md](docs/MERCADO_LITERATURA.md)**.

---



## 🏛️ Arquitectura del sistema



### Aplicación

Consultas e interacciones sobre el vademécum son **determinísticas** (`src/tools/`, grafo). El agente y los resúmenes consumen el mismo corpus y el esquema vía **tools** documentadas en `src/agents/` y `docs/AGENTE_PACIENTE.md`.

```
                    Final/vademecum_graph.db
                              │
        ┌─────────────────────┼─────────────────────┐
        ▼                     ▼                     ▼
 check_interactions      Streamlit (app.py)    src/agents/
 CLI + vistas de grafo   formulario médico     AgentePaciente
        │                vista paciente        tools T1/T2/T3
        │                     ├── data/treatment.db      │
        └── buscador ─────────┘   (esquemas, tomas)      │
                                                          ▼
                                                    src/llm/
                                               cliente intercambiable
                                            llama.cpp local · Groq respaldo
                                                          │
                                                    src/seguimiento/
                                                 extractor de eventos
                                              resumen previo / posterior
```

Detalle del cliente LLM (modos, variables de entorno, GPU): **[docs/LLM.md](docs/LLM.md)**.

### Pipeline de datos (origen del vademécum)

Extracción desde [ar.prvademecum.com](https://ar.prvademecum.com), limpieza y carga al grafo. Detalle de fuentes, fechas y volúmenes en **[docs/DATOS.md](docs/DATOS.md)**.

```
                  ┌──────────────────────────────────────────────┐
                  │          Pipeline de Scraping & ETL          │
                  │   (Playwright + BeautifulSoup + Pandas)      │
                  └──────────────────────┬───────────────────────┘
                                         │
                                         ▼
                  ┌──────────────────────────────────────────────┐
                  │             Datasets en Final/               │
                  │  • Productos  • Sustancias  • Laboratorios   │
                  └──────────────────────┬───────────────────────┘
                                         │
                                         ▼
                  ┌──────────────────────────────────────────────┐
                  │  Grafo (NetworkX) + SQLite                   │
                  │       vademecum_graph.db                     │
                  │  (volúmenes → sección resumen más abajo)     │
                  └──────────────────────────────────────────────┘
```

---



## 📂 Estructura del Repositorio

```text
Vademecum/
├── Final/                               # 🔒 Datasets Finales y Artefactos de Producción
│   ├── vademecum_graph.db               # Base SQLite indexada del Grafo (19.087 interacciones)
│   ├── vademecum_graph.json             # Grafo de red exportado en JSON
│   ├── vademecum_laboratorios.csv       # Catálogo maestro de laboratorios
│   ├── vademecum_productos.csv          # Catálogo maestro de productos comerciales
│   ├── vademecum_sustancias.csv         # Fichas técnicas de principios activos
│   └── vademecum_finetune_train.jsonl   # Artefacto histórico de fine-tuning (ver PLAN D-05)
│
├── data/
│   ├── treatment.db                     # Esquemas, tomas y seguimiento de pacientes reales
│   ├── synthetic/                       # Cohorte sintética (excluida de git; make cohorte)
│   ├── eval/                            # Trazas de evaluación y RESULTADOS.md
│   └── intermediate/                    # Datos intermedios de ETL
│
├── src/                                 # Código Fuente Modular
│   ├── config.py                        # Configuración centralizada de rutas dinámicas
│   │
│   ├── llm/                             # Cliente LLM intercambiable
│   │                                    #   simulado · llama.cpp local · Groq de respaldo
│   │
│   ├── agents/                          # Agente del paciente (loop, tools, prompts)
│   │   └── AgentePaciente               # Herramientas T1 / T2 / T3
│   │
│   ├── seguimiento/                     # Extractor de eventos, resumen previo/posterior
│   │   ├── resumen.py                   # Resumen previo (antes de consulta)
│   │   └── resumen_posterior.py         # Resumen posterior (tras consulta)
│   │
│   ├── evaluacion/                      # Scripts de benchmark (H1–H4)
│   │   └── casos_agente, velocidad, costos, reporte
│   │
│   ├── treatment/                       # Esquema de tomas, calendario .ics
│   ├── synthetic/                       # Generador de cohorte sintética
│   │
│   ├── scraping/                        # 1. Módulo de Extracción Web
│   ├── etl/                             # 2. Módulo de Limpieza y Transformación
│   ├── graph/                           # 3. Construcción del Grafo de Conocimiento
│   ├── dataset/                         # Generador del JSONL histórico (ver PLAN D-05)
│   │
│   ├── tools/                           # Motor de consulta y evaluación clínica
│   │   └── check_interactions.py
│   │
│   └── ui/                              # Componentes del Visualizador Interactivo
│       ├── __init__.py
│       ├── graph_renderer.py
│       ├── esquema_views.py             # Vistas médico y paciente (pestañas)
│       └── views.py
│
├── app.py                               # 🚀 Aplicación Web Interactiva (Streamlit)
├── check_interactions.py                # Wrapper CLI para ejecución directa
├── Makefile                             # Atajos: setup, test, app, eval, cohorte, …
├── .env.example                         # Variables de entorno (copiar a .env)
├── requirements.txt                     # Dependencias del entorno
├── .gitignore
├── BITACORA.md                          # 📜 Registro histórico de hitos
└── README.md
```

---



## 🚀 Instalación y Requisitos



### 1. Clonar e instalar dependencias

```bash
# Crea el entorno virtual e instala dependencias de una vez
make setup
```

Alternativa sin `make`:

```bash
python3 -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```



### 2. Configurar variables de entorno

```bash
cp .env.example .env
# Editar .env si es necesario; la variable clave es LLM_MODO
```


| `LLM_MODO` | Descripción                                                                                                      |
| ---------- | ---------------------------------------------------------------------------------------------------------------- |
| `simulado` | **Default.** No se conecta a ningún modelo real; los tests pasan sin GPU ni API key.                             |
| `local`    | llama.cpp corriendo en la misma PC (`LLM_BASE_URL`). Ver **[docs/INSTRUCTIVO_GPU.md](docs/INSTRUCTIVO_GPU.md)**. |
| `groq`     | Groq como principal o respaldo (`LLM_RESPALDO=groq`, requiere `LLM_RESPALDO_API_KEY`).                           |


> **Nota:** con `LLM_MODO=simulado` (el valor por defecto) todos los tests pasan sin GPU ni API key. Para levantar llama.cpp en GPU, seguir **[docs/INSTRUCTIVO_GPU.md](docs/INSTRUCTIVO_GPU.md)**.

---



## ▶️ Ejecutar la aplicación

```bash
make app
# equivalente a: streamlit run app.py
```



### Modos de la aplicación (sidebar)

El control **«Selecciona la Vista»** elige uno de cinco modos:


| Vista                               | Descripción                                                                                                                                |
| ----------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------ |
| 🩺 **Médico: esquema del paciente** | Alta de médico y pacientes, indicación de medicación, consultas, panel de seguimiento (adherencia, alertas) y resúmenes asistidos por LLM. |
| 🙋 **Paciente: mi tratamiento**     | Agenda de tomas, chat con el agente, reporte de eventos y consulta del esquema en solo lectura.                                            |
| 💊 **Evaluador de Combinaciones**   | Subgrafo y alertas para dos o más medicamentos (motor determinístico sobre el vademécum).                                                  |
| 🔍 **Explorador de Entidades**      | Grafo local (ego-graph) alrededor de un producto, sustancia o laboratorio.                                                                 |
| 🌐 **Red Global de Interacciones**  | Visualización del mapa de interacciones entre sustancias, con filtros y tabla.                                                             |


Los modos médico y paciente implementan el **seguimiento clínico**; los tres restantes permiten **explorar y auditar** el corpus e interacciones del snapshot (`Final/vademecum_graph.db`).

### Pestañas — vista **Médico**

1. **Esquema vigente** — medicación activa del paciente.
2. **Seguimiento** — adherencia, alertas; **Generar resumen previo** (LLM).
3. **Indicar medicación** — autocompletado del vademécum; chequeo de duplicidad e interacción antes de confirmar.
4. **Consultas** — historial; **Resumen para el paciente** (resumen posterior con LLM).



### Pestañas — vista **Paciente** (identificación por ID)

1. **Mi agenda** — registro de tomas (**Tomada** / **No la tomé**); exportación **.ics**.
2. **Chat asistente** — `AgentePaciente` (herramientas T1–T3; modelo según `.env`).
3. **Reportar evento** — texto libre del paciente; extracción de evento y alertas al médico cuando corresponde.
4. **Mi esquema** — tratamiento vigente en solo lectura (contexto compartido con el agente).

---



## ✅ Verificación

```bash
make test
# equivalente a: python -m pytest -q
```

**361 tests passed.** Suite en `tests/` (tratamiento, herramientas, agente, generador sintético, evaluación, etc.). Configuración en `pytest.ini`.

> Los tests **no llaman a ningún modelo real**: pasan en modo simulado (`LLM_MODO=simulado`) sin GPU ni API key.

---



## 🧪 Datos de prueba / cohorte sintética

```bash
make cohorte
```

Genera **60 pacientes sintéticos** (semilla 7, 30 días simulados) y escribe en `data/synthetic/`:

- `treatment_sint.db` — lo que ve la app.
- `gt_sint.db` — verdad de terreno para evaluación.

La misma semilla produce siempre la misma cohorte; la partición dev/test es fija para garantizar reproducibilidad.

Parámetros ajustables: `make cohorte COHORTE_N=60 COHORTE_SEED=7 COHORTE_DIAS=30`.

---



## 📐 Evaluación del sistema (H1–H4)

Hipótesis, métricas, baselines y reglas de partición: **[docs/PLAN.md](docs/PLAN.md)** §5. Casos semilla del agente: **[docs/CASOS_AGENTE_PACIENTE.md](docs/CASOS_AGENTE_PACIENTE.md)**.

```bash
make eval          # todas las evaluaciones sobre dev + reporte
make reporte       # genera data/eval/RESULTADOS.md con resumen H1–H4
make velocidad     # TTFT, tokens/s y consumo de GPU del modelo configurado
make costos        # costo y latencia por tarea desde las trazas de eval
make eval-final CONFIRMO=si   # corrida única sobre partición test (congelar código antes de ejecutar)
```

> `make eval-final CONFIRMO=si` es **irreversible y se corre una sola vez** con el código congelado; los resultados quedan en `data/eval/final/`.

---



## 📊 Volumen del snapshot (resumen)

Copia fija del vademécum en `Final/vademecum_graph.db` (medición **01/12/2026**). Tablas de unión, desglose de interacciones, cobertura de monografías, licencia y limitaciones: **[docs/DATOS.md](docs/DATOS.md)** (§3–§9).


| Métrica                                 | Registros       |
| --------------------------------------- | --------------- |
| Productos comerciales                   | 8.349           |
| Sustancias (principios activos)         | 2.647           |
| Interacciones (`sustancia_interaccion`) | 19.087          |
| Nodos / aristas del grafo exportado     | 11.555 / 43.178 |


Si se regenera el grafo, actualizar primero la ficha `DATOS.md` y luego estas cifras.

---



## 💡 Consultar interacciones por CLI

```bash
python check_interactions.py 'Sintrom' 'Ibupirac'
```

Se puede escribir una marca, un principio activo (`Ibuprofeno`) o un código (`pv-3989`). Si el nombre es ambiguo, el verificador **no adivina**: lista los candidatos con su código.

Las vistas gráficas equivalentes están en la aplicación web: **Evaluador de Combinaciones**, **Explorador de Entidades** y **Red Global de Interacciones**.

---



## 🔄 Regeneración del corpus (sección de referencia)

Regenerar el grafo tras actualizar datos

```bash
python3 src/graph/build_vademecum_graph.py
```

Vuelve a generar `Final/vademecum_graph.db` y `vademecum_graph.json`. Tras regenerar, actualizar volúmenes en **[docs/DATOS.md](docs/DATOS.md)**.

Regenerar JSONL histórico (`generate_finetune_dataset.py`)

```bash
python3 src/dataset/generate_finetune_dataset.py
```

No forma parte del flujo de instalación ni de la aplicación de seguimiento (artefacto histórico; ver PLAN D-05).

---



## 📜 Documentación

- **[docs/DATOS.md](docs/DATOS.md)** — ficha de datos (origen, fechas, volúmenes, cobertura, licencia).
- **[docs/LLM.md](docs/LLM.md)** — cliente LLM: modos, variables de entorno, llama.cpp, Groq.
- **[docs/INSTRUCTIVO_GPU.md](docs/INSTRUCTIVO_GPU.md)** — cómo levantar llama.cpp en GPU.
- **[docs/PLAN.md](docs/PLAN.md)** — objetivo, roles médico/paciente, MoSCoW, hipótesis y decisiones.
- **[docs/MODELO_DATOS.md](docs/MODELO_DATOS.md)** — tratamiento, permisos, adherencia, sintéticos.
- **[docs/AGENTE_PACIENTE.md](docs/AGENTE_PACIENTE.md)** — agente, tools y criterios de respuesta.
- **[docs/CASOS_AGENTE_PACIENTE.md](docs/CASOS_AGENTE_PACIENTE.md)** — casos semilla para probar el agente.
- **[docs/HALLAZGOS.md](docs/HALLAZGOS.md)** — revisión inicial del repositorio y hallazgos abiertos.
- **[BITACORA.md](BITACORA.md)** — hitos de scraping, ETL, grafo y UI.

