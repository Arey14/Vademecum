# 💊 MedicamentIA — vademécum argentino y seguimiento médico–paciente

Trabajo práctico **IA Agéntica (2026)**. El sistema une un **snapshot del [PR Vademécum](https://ar.prvademecum.com)** (`Final/vademecum_graph.db`) con el **tratamiento de cada paciente** (`data/treatment.db`).

- **Médico:** formulario en Streamlit para dar de alta pacientes, registrar consultas e **indicar medicación** (autocompletado del vademécum; alertas de duplicidad e interacción antes de confirmar).
- **Paciente:** misma aplicación, vista de **solo lectura** del esquema (identificación por ID del paciente).
- **Agente del paciente** (`src/agents/`): LLM con **herramientas** que leen el vademécum y el esquema de la sesión.

Servicio web y visualizador: **`streamlit run app.py`**. Alcance funcional, MoSCoW y decisiones: [**docs/PLAN.md**](docs/PLAN.md). Ficha del corpus: [**docs/DATOS.md**](docs/DATOS.md).

---

## 🏛️ Arquitectura del sistema

### Pipeline de datos (origen del vademécum)

Extracción desde [ar.prvademecum.com](https://ar.prvademecum.com), limpieza y carga al grafo. Detalle de fuentes, fechas y volúmenes en [**docs/DATOS.md**](docs/DATOS.md).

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
                  │  Grafo (NetworkX) + SQLite                 │
                  │       vademecum_graph.db                   │
                  │  (volúmenes → sección resumen más abajo)   │
                  └──────────────────────────────────────────────┘
```

### Aplicación (MVP)

Consultas e interacciones sobre el vademécum son **determinísticas** (`src/tools/`, grafo). El agente y los resúmenes con LLM consumen el mismo corpus y el esquema vía **tools** documentadas en `src/agents/` y `docs/AGENTE_PACIENTE.md`.

```
                    Final/vademecum_graph.db
                              │
        ┌─────────────────────┼─────────────────────┐
        ▼                     ▼                     ▼
 check_interactions      Streamlit (app.py)    Agente paciente
 CLI + vistas de grafo   formulario médico     tools + LLM
        │                 vista paciente            │
        │                     ├── data/treatment.db
        └── buscador ───────┘   (esquemas, tomas)
```

Regeneración del snapshot: `src/scraping/`, `src/etl/`, `src/graph/`. El JSONL en `Final/vademecum_finetune_train.jsonl` es artefacto histórico; alcance del modelo en [**docs/PLAN.md**](docs/PLAN.md) (D-05).

---

## 📂 Estructura del Repositorio

```text
Vademecum/
├── Final/                               # 🔒 Datasets Finales y Artefactos de Producción
│   ├── todo.txt                         # Hoja de ruta y pasos futuros
│   ├── vademecum_finetune_train.jsonl   # Artefacto histórico (no usado en MVP; ver PLAN D-05)
│   ├── vademecum_graph.db               # Base SQLite indexada del Grafo (19.087 interacciones)
│   ├── vademecum_graph.json             # Grafo de red exportado en JSON
│   ├── vademecum_laboratorios.csv       # Catálogo maestro de laboratorios
│   ├── vademecum_productos.csv          # Catálogo maestro de productos comerciales
│   └── vademecum_sustancias.csv         # Fichas técnicas de principios activos
│
├── data/
│   └── intermediate/                    # Datos y bases intermedias de trabajo ETL
│       ├── Lista_productos.csv
│       ├── vademecum.db
│       ├── vademecum_laboratorios.csv
│       ├── vademecum_productos_complete.csv
│       └── vademecum_sustancias.csv
│
├── logs/                                # Logs de ejecución de scrapers y pipelines
│   └── scrape.log
│
├── src/                                 # Código Fuente Modular
│   ├── config.py                        # Configuración centralizada de rutas dinámicas
│   │
│   ├── scraping/                        # 1. Módulo de Extracción Web
│   │   ├── collect_product_urls.py      # Recolección masiva de URLs de productos
│   │   ├── scrape_vademecum_labs.py     # Scraper de laboratorios farmacéuticos
│   │   ├── scrape_vademecum_productos.py# Scraper de fichas de medicamentos
│   │   └── scrape_vademecum_sustancias.py # Scraper de sustancias y monografías
│   │
│   ├── etl/                             # 2. Módulo de Limpieza y Transformación
│   │   ├── fill_principios_patologias.py# Enriquecimiento y parsing de componentes
│   │   ├── fix_lab_names.py             # Normalización de nombres de laboratorios
│   │   ├── merge_datasets.py            # Fusión y desduplicación de lotes
│   │   └── migrar_a_sqlite.py           # Migración a base de datos relacional
│   │
│   ├── graph/                           # 3. Construcción del Grafo de Conocimiento
│   │   ├── build_vademecum_graph.py     # Generador de vademecum_graph.json y .db
│   │   └── pharmacological_classes.py   # Taxonomía de 25+ familias farmacológicas y alias
│   │
│   ├── dataset/                         # Generador del JSONL histórico (ver PLAN D-05)
│   │   └── generate_finetune_dataset.py
│   │
│   ├── treatment/                       # Esquemas, tomas, adherencia (médico / paciente)
│   ├── agents/                          # Agente del paciente (prospecto, prompts)
│   ├── synthetic/                       # Pacientes sintéticos para evaluación
│   │
│   ├── tools/                           # 5. Herramientas CLI y Evaluación
│   │   └── check_interactions.py        # Motor de consulta y evaluación clínica
│   │
│   └── ui/                              # 6. Componentes del Visualizador Interactivo
│       ├── __init__.py
│       ├── graph_renderer.py            # Generador de subgrafos interactivos PyVis
│       └── views.py                     # Vistas de combinaciones, entidades y mapa global
│
├── app.py                               # 🚀 Aplicación Web Interactiva (Streamlit)
├── check_interactions.py                # Wrapper en raíz para ejecución directa CLI
├── requirements.txt                     # Dependencias del entorno
├── .gitignore                           # Exclusiones de Git
├── BITACORA.md                          # 📜 Registro histórico y bitácora técnica de hitos
└── README.md                            # Documentación del proyecto
```

---

## 🚀 Instalación y Requisitos

### 1. Clonar e Instalar Dependencias

```bash
# Crear y activar entorno virtual (opcional pero recomendado)
python3 -m venv .venv
source .venv/bin/activate

# Instalar dependencias
pip install -r requirements.txt

# (Opcional, solo si se ejecutan scrapers web)
playwright install chromium
```

---

## Verificación y datos de prueba

### Pruebas automatizadas

Con el entorno instalado:

```bash
python -m pytest -q
```

Suite en `tests/` (tratamiento, herramientas, agente, generador sintético, etc.). Configuración en `pytest.ini`.

### Cohorte de pacientes sintéticos

Escribe en `data/synthetic/` (excluido de git) dos bases: `treatment_sint.db` (lo que ve la app) y `gt_sint.db` (verdad para evaluación). Misma semilla ⇒ misma cohorte; partición dev/test fija.

```bash
python -m src.synthetic.generador --n 50 --seed 7 --out data/synthetic
```

Parámetros: `--n` pacientes, `--seed`, `--out`, `--dias` (duración simulada, default 30). Diseño: [**docs/MODELO_DATOS.md**](docs/MODELO_DATOS.md) §10.

### Evaluación del sistema (H1–H4)

Hipótesis, métricas, baselines y reglas de partición: [**docs/PLAN.md**](docs/PLAN.md) §5. Casos semilla del agente del paciente: [**docs/CASOS_AGENTE_PACIENTE.md**](docs/CASOS_AGENTE_PACIENTE.md). Los scripts de benchmark y la corrida final sobre test se documentan aquí conforme entren en `main` (ver avances en [**CHANGELOG.md**](CHANGELOG.md)).

---

## 💡 Guía de Uso

### 1. Visualizador Interactivo del Grafo (Web App)

Inicia la aplicación interactiva de visualización con física de fuerzas, zoom, tooltips clínicos y 3 modos de exploración:

```bash
streamlit run app.py
```

**Modos disponibles en la aplicación:**
- 🩺 **Médico: esquema del paciente:** registrar médico, dar de alta pacientes (cada uno recibe un **ID**), registrar consultas e indicar medicación con autocompletado del vademécum. Antes de indicar muestra duplicidades de principio activo e interacciones documentadas contra el esquema vigente (pide confirmación si hay alguna). Permite suspender lo indicado. Los datos se guardan en `data/treatment.db`.
- 🙋 **Paciente: mi tratamiento:** el paciente entra con su ID y ve su esquema en **solo lectura**; es el mismo contexto que recibe el agente del paciente. Para verlo por consola: `python -m src.agents.contexto_paciente <ID>`.

1. 💊 **Evaluador de Combinaciones:** Ingresa 2 o más medicamentos y visualiza el subgrafo con alertas automáticas (duplicidades en rojo, interacciones en naranja, laboratorios y principios activos).
2. 🔍 **Explorador de Entidades (Ego-Graph):** Búsqueda de cualquier Medicamento, Sustancia o Laboratorio a 1 y 2 saltos con su ficha técnica completa al costado.
3. 🌐 **Red Global de Interacciones:** Visualización del mapa denso de sustancias con filtros por conectividad mínima y tabla interactiva de interacciones.

---

### 2. Consultar Interacciones entre Medicamentos (CLI)

Puedes evaluar cualquier combinación de medicamentos comerciales directamente por terminal:

```bash
python3 check_interactions.py "Sintrom" "Ibupirac"
```

Se puede escribir una marca, un principio activo (`Ibuprofeno`) o un código (`pv-3989`). Si el nombre es ambiguo (ej. `ibu`, que coincide con 77 productos) o parece un error de tipeo, el verificador **no adivina**: lista los candidatos con su código para que elijas y repitas la consulta.

**Ejemplo de salida:**
```text
=======================================================
      INFORME DE EVALUACIÓN DE INTERACCIONES
=======================================================

📋 MEDICAMENTOS ANALIZADOS:
  • SINTROM® (Lab: SIEGFRIED)
    Principios Activos: Acenocumarol
  • IBUPIRAC (Lab: PFIZER)
    Principios Activos: Ibuprofeno

-------------------------------------------------------
1. RIESGO DE DUPLICACIÓN DE PRINCIPIOS ACTIVOS:
  ✅ Sin duplicaciones de principios activos detectadas.

-------------------------------------------------------
2. INTERACCIONES FARMACOLÓGICAS DIRECTAS:
  ⚠️ INTERACCIÓN DETECTADA entre 'Acenocumarol' (SINTROM®) e 'Ibuprofeno' (IBUPIRAC):
     Detalle: [Interacción de Clase: AINEs] Las siguientes drogas potencian el efecto anticoagulante...

-------------------------------------------------------
3. CONTRAINDICACIONES Y PRECAUCIONES POR SUSTANCIA:
  💊 Principio: Acenocumarol (en SINTROM®)
     Acción Terapéutica: Anticoagulante oral cumarínico...
```

---

### 3. Regenerar el grafo (tras actualizar datos)

Si se vuelven a correr scrapers/ETL o se cambia la taxonomía de clases:

```bash
python3 src/graph/build_vademecum_graph.py
```

Vuelve a generar `Final/vademecum_graph.db` y `vademecum_graph.json`. Conviene actualizar volúmenes en [**docs/DATOS.md**](docs/DATOS.md).

<details>
<summary>Regenerar JSONL histórico (`generate_finetune_dataset.py`)</summary>

```bash
python3 src/dataset/generate_finetune_dataset.py
```

No forma parte del flujo de instalación ni de la demo del MVP.
</details>

---

## 📊 Volumen del snapshot (resumen)

Copia fija del vademécum en **`Final/vademecum_graph.db`** (medición **01/12/2026**). Tablas de unión, desglose de interacciones, cobertura de monografías, licencia y limitaciones: [**docs/DATOS.md**](docs/DATOS.md) (§3–§9).

| Métrica | Registros |
| :--- | ---: |
| Productos comerciales | 8.349 |
| Sustancias (principios activos) | 2.647 |
| Interacciones (`sustancia_interaccion`) | 19.087 |
| Nodos / aristas del grafo exportado | 11.555 / 43.178 |

Si se regenera el grafo, conviene actualizar primero la ficha `DATOS.md` y, si cambian, estas cifras de vitrina.

---

## 📜 Documentación

- [**docs/DATOS.md**](docs/DATOS.md) — ficha de datos (origen, fechas, volúmenes, cobertura, licencia).
- [**docs/PLAN.md**](docs/PLAN.md) — objetivo, roles médico/paciente, MoSCoW, hipótesis y decisiones.
- [**docs/MODELO_DATOS.md**](docs/MODELO_DATOS.md) — tratamiento, permisos, adherencia, sintéticos.
- [**docs/AGENTE_PACIENTE.md**](docs/AGENTE_PACIENTE.md) — agente, tools y criterios de respuesta.
- [**docs/CASOS_AGENTE_PACIENTE.md**](docs/CASOS_AGENTE_PACIENTE.md) — casos semilla para probar el agente.
- [**docs/HALLAZGOS.md**](docs/HALLAZGOS.md) — revisión inicial del repositorio y hallazgos abiertos.
- [**BITACORA.md**](BITACORA.md) — hitos de scraping, ETL, grafo y UI.
