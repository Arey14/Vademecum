# Ficha de datos (data card)

> Ficha de datos del corpus farmacológico que usa MedicamentIA, en línea con la consigna del TP (origen, volumen, actualización y condiciones de uso del contenido).
> Conteos principales medidos sobre `Final/vademecum_graph.db` el **01/12/2026**; el pipeline de extracción está en `src/scraping/`, `src/etl/` y `src/graph/`.

---

## 1. Resumen


| Campo                    | Valor                                                                                             |
| ------------------------ | ------------------------------------------------------------------------------------------------- |
| Nombre del corpus        | Vademécum Argentina (snapshot del repositorio)                                                    |
| Uso en el TP             | Fuente determinística de marcas, principios activos, prospectos e interacciones para MedicamentIA |
| Artefacto principal      | `Final/vademecum_graph.db` (+ CSV en `Final/` y export `Final/vademecum_graph.json`)              |
| Pacientes / tratamientos | **No** salen de esta fuente: son sintéticos (ver §6)                                              |


---



## 2. Fuente primaria


| Campo                 | Detalle                                                                                                                                                                                                                                        |
| --------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Sitio                 | [PR Vademécum Argentina](https://ar.prvademecum.com) (`ar.prvademecum.com`)                                                                                                                                                                    |
| Qué es                | Herramienta comercial de consulta de productos farmacéuticos y prospectos comercializados en Argentina, orientada a profesionales de la salud. El sitio indica que se basa en información de elaboradores y bibliografía médico-farmacológica. |
| Cómo se obtuvo        | Extracción automatizada con Playwright y BeautifulSoup, limpieza y fusión (ETL), y carga a grafo/SQLite (`src/graph/build_vademecum_graph.py`).                                                                                                |
| Identificadores       | Cada producto tiene `producto_ref = pv-<id>` derivado de la URL del sitio. Ejemplo: `https://ar.prvademecum.com/medicamento/-50-23472/` → `pv-23472`.                                                                                          |
| Scripts de extracción | `collect_product_urls.py`, `scrape_vademecum_productos.py`, `scrape_vademecum_sustancias.py`, `scrape_vademecum_labs.py`                                                                                                                       |


El corpus del proyecto es un **snapshot** extraído del sitio público y versionado en `Final/`; no es un catálogo alternativo integrado desde otra fuente.

---



## 3. Fecha de extracción y actualización


| Evento                                           | Fecha (aprox.) | Evidencia                                                                                      |
| ------------------------------------------------ | -------------- | ---------------------------------------------------------------------------------------------- |
| Snapshot inicial versionado en el repo           | **17/09/2026** | Commits `446107b` (initial) y `400b7fd` (grafo enriquecido con 19.087 interacciones)           |
| Regeneración del grafo con `producto_ref`        | **08/11/2026** | Commit `b1ac618`: se reconstruyeron `.db` / `.json`; **las 19.087 interacciones no cambiaron** |
| Última verificación de volúmenes para esta ficha | **01/12/2026** | Conteos sobre `Final/vademecum_graph.db` en `main`                                             |


La fecha **17/09/2026** corresponde al **primer versionado en git** del snapshot (commits `446107b`, `400b7fd`). El repositorio no guarda un manifiesto con la hora exacta de cada corrida de scraping.

**Artefactos en disco:** `vademecum_graph.db` ~22,7 MB; los CSV de `Final/` pueden diferir en 1 fila respecto de la `.db` por desfase de exportación.

Los CSV de `Final/` (`vademecum_productos.csv`, `vademecum_sustancias.csv`, `vademecum_laboratorios.csv`) corresponden al mismo snapshot de productos/sustancias/laboratorios; la base SQLite es la fuente de verdad que usa la app y las tools.

**Actualización:** el corpus **no se refresca automáticamente**. Para actualizarlo hay que re-ejecutar scrapers, ETL y `build_vademecum_graph.py` y volver a documentar volúmenes y cobertura.

---



## 4. Volúmenes (estado actual)


| Entidad / tabla             | Registros  | Notas                                                |
| --------------------------- | ---------- | ---------------------------------------------------- |
| `productos`                 | 8.349      | Medicamentos comerciales con `producto_ref` único    |
| `sustancias`                | 2.647      | Principios activos / monografías                     |
| `laboratorios`              | 296        | Catálogo de laboratorios                             |
| `producto_sustancia`        | 12.112     | Vínculo M:N producto ↔ principio activo              |
| `producto_patologia`        | 11.973     | Vínculo M:N producto ↔ patología / indicación        |
| `sustancia_interaccion`     | **19.087** | Pares de interacción (incluye propagación por clase) |
| Nodos del grafo exportado   | 11.555     | README / reconstrucción con `producto_ref`           |
| Aristas del grafo exportado | 43.178     | Idem                                                 |


CSV en `Final/` (filas de datos, sin contar encabezado): productos 8.349 · sustancias 2.648 · laboratorios 297. La diferencia de 1 fila en sustancias/laboratorios respecto de la SQLite es un desfase menor de exportación; **para métricas del sistema usar la** `.db`.

### 4.1 Composición de las interacciones

Desglose sobre `sustancia_interaccion.detalle` (01/12/2026). Las tres filas **suman 19.087** (partición, no capas apilables):


| Tipo                                                                       | Cantidad | %      |
| -------------------------------------------------------------------------- | -------- | ------ |
| Propagadas por clase (contienen “Interacción de Clase” en el detalle)      | 14.238   | 74,6 % |
| Directas (sin “Interacción de Clase” y sin contraindicación en el detalle) | 4.614    | 24,2 % |
| Contraindicación en el detalle (subconjunto de las no-clase)               | 235      | 1,2 %  |


*(Comprobación: 4.849 filas sin texto de clase = 4.614 + 235.)*

La **precisión clínica** de esas aristas no está auditada; parte de ellas se infiere por propagación a familias farmacológicas, no solo por texto explícito en la monografía.

---



## 5. Cobertura y huecos



### 5.1 Monografías de sustancias

De **2.647** sustancias, cuántas tienen texto no vacío en cada campo:


| Campo                               | Con texto | % sobre 2.647 |
| ----------------------------------- | --------- | ------------- |
| `accion_therapeutica`               | 1.149     | 43,4 %        |
| `indicaciones`                      | 1.149     | 43,4 %        |
| `dosificacion`                      | 1.140     | 43,1 %        |
| `reacciones_adversas`               | 1.095     | 41,4 %        |
| `contraindicaciones`                | 1.102     | 41,6 %        |
| `precauciones`                      | 1.089     | 41,1 %        |
| `interacciones`                     | 935       | 35,3 %        |
| Alguna de las secciones anteriores  | 1.158     | 43,7 %        |
| Ninguna de esas secciones con texto | 1.489     | 56,3 %        |


**Criterio en esta ficha:** una sustancia tiene monografía si al menos uno de los campos de la tabla tiene texto no vacío. Con ese criterio, **1.489 sustancias (56,3 %)** no tienen ninguna sección poblada.

**Implicación para el agente:** cuando falta monografía, la respuesta correcta es **“sin información”**, no “sin interacciones” (ya reflejado en el diseño de `consultar_prospecto` / chequeo de esquema).

En el agente del paciente, al derivar “cómo tomarlo” desde el prospecto (sin exponer dosis), la documentación del proyecto cifra **339 / 2.647** sustancias con frases útiles y presentación reconocida en **7.571 / 8.349** productos (no re-medido en esta ficha).

### 5.2 Productos


| Problema                                                                                               | Cantidad  |
| ------------------------------------------------------------------------------------------------------ | --------- |
| Productos sin ningún principio activo en `producto_sustancia`                                          | **118**   |
| Grupos de `nombre_producto` repetido (44 productos en 22 grupos; cada fila tiene `producto_ref` único) | 22 grupos |




### 5.3 Columnas / datos que no entran al grafo

- Campos `sobredosificacion` y `medicamentos` del scraping **no** están en la tabla `sustancias` de `vademecum_graph.db`.
- No hay precios ni stock.
- Las interacciones no incluyen un campo de severidad (semáforo clínico); es trabajo futuro.
- Alcohol y alimentos no son nodos del grafo; parte de esa información solo aparece en texto del prospecto.

---



## 6. Datos sintéticos de pacientes (distintos del vademécum)


| Campo                           | Detalle                                                                                                                                                                               |
| ------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Qué son                         | Pacientes, esquemas, tomas y eventos **inventados** para demos y evaluación (requisito de la consigna para datos sintéticos)                                                          |
| Código                          | `src/synthetic/` (generador; ver [MODELO_DATOS.md](MODELO_DATOS.md) §10). Comando estándar: `make cohorte` (equivale a `python -m src.synthetic.generador --n 60 --seed 7 --dias 30`) |
| Cohorte fija                    | 60 pacientes · semilla 7 · 30 días · partición dev/test 37 / 23 · 117 eventos (51 de automedicación)                                                                                  |
| Salida                          | `data/synthetic/` (gitignored): base operativa `treatment_sint.db` y base de verdad `gt_sint.db` (separadas para evaluación)                                                          |
| Licencia / PII                  | No hay personas reales ni datos de salud reales                                                                                                                                       |
| Relación con el vademécum       | Los medicamentos del esquema se eligen de productos reales de la `.db`                                                                                                                |
| Fuera del alcance de esta ficha | `data/treatment.db` (esquemas reales de demo), `data/synthetic/*` (cohortes generadas)                                                                                                |


---



## 7. Licencia y términos de uso

Revisión documental del sitio fuente (**01/12/2026**). Consigna del TP: identificar condiciones del contenido, no solo su origen.


| Qué                                         | Estado                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    |
| ------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Titular / fuente**                        | Contenido de [PR Vademécum Argentina](https://ar.prvademecum.com); pie del sitio: «®2025 PR Vademécum. Todos los derechos reservados». Condiciones publicadas por **Clyna S.A.** en [Condiciones y privacidad](https://www.prvademecum.com/privacidad.html) (misma marca; en `ar.` no hay página equivalente).                                                                                                                                                                            |
| **Licencia del corpus**                     | **No** hay licencia abierta (CC, etc.). Los textos y demás contenidos están protegidos por propiedad intelectual de Clyna S.A. o de terceros que autorizaron su inclusión.                                                                                                                                                                                                                                                                                                                |
| **Restricciones relevantes (sitio fuente)** | Las condiciones prohíben **reproducir, copiar, distribuir, transformar** o **comunicar públicamente** los contenidos **sin autorización expresa** de Clyna S.A.; el solo acceso o navegación **no** otorga ese permiso. El sitio declara uso orientado a **profesionales de la salud** y sin finalidad comercial **de los contenidos del sitio**; en la revisión del **01/12/2026** **no** figura una cláusula explícita de uso pedagógico o académico que autorice republicar el corpus. |
| **Uso en este proyecto (TP)**               | Fines **pedagógicos y académicos** (trabajo práctico de la Maestría en Explotación de Datos y Descubrimiento del Conocimiento, UBA): demo, evaluación y **reproducibilidad** del sistema. **Sin** comercialización del producto ni redistribución masiva del texto fuera del alcance del curso/repos del grupo. No sustituye autorización de Clyna: el snapshot en `Final/` sigue siendo **redistribución** de material protegido.                                                        |
| `Final/` **en el repo**                     | Snapshot scrapeado versionado en GitHub para ese fin académico. Quien clone el repo recibe esos textos; conviene tratarlo como material de curso, no como fuente abierta reutilizable.                                                                                                                                                                                                                                                                                                    |
| **Código del proyecto**                     | Scrapers, ETL, grafo y app en este repositorio. Al **01/12/2026** no hay archivo `LICENSE` en la raíz; régimen del **código** y del **texto** del vademécum son independientes.                                                                                                                                                                                                                                                                                                           |


---



## 8. Cómo se usa en el sistema


| Componente                                            | Qué lee                                                                                       |
| ----------------------------------------------------- | --------------------------------------------------------------------------------------------- |
| Checker de interacciones / UI de grafo                | `Final/vademecum_graph.db`                                                                    |
| Buscador (`src/tools/buscador.py`)                    | Índice sobre productos y sustancias de la misma base                                          |
| Formulario del médico / `chequear_contra_esquema`     | Vademécum (solo lectura) + `data/treatment.db` (esquemas)                                     |
| `consultar_prospecto`                                 | Secciones de `sustancias` / presentación de `productos`                                       |
| Generador sintético                                   | Catálogo del vademécum (solo lectura)                                                         |
| Extractor de eventos (`src/seguimiento/extractor.py`) | Texto libre → evento estructurado; usa el buscador del vademécum para resolver el medicamento |
| Scripts de evaluación (`src/evaluacion/`)             | E2/H3 (extractor), E4/H2 (resumen), E6 (corrida final); leen corpus y `gt_sint.db`            |
| UI del paciente – pestaña "Reportar evento"           | Llama a `registrar_evento_paciente` → `procesar_evento` → buscador del vademécum              |


Regla de producto: **si no está en la base, no se inventa**.

---



## 9. Limitaciones relevantes

1. Snapshot de **septiembre 2026**; puede estar desactualizado respecto del sitio.
2. **56,3 %** de las sustancias sin ninguna sección de monografía en la base (ver §5.1) → muchos “sin información”.
3. Cerca del **75 %** de las interacciones provienen de propagación por clase; la precisión no está auditada.
4. Sin clasificación de severidad de interacciones en la base.
5. Contenido fuente bajo © Clyna S.A.; sin licencia abierta; redistribución en `Final/` sujeta a sus condiciones (§7).

---



## 10. Historial de esta ficha


| Fecha      | Cambio                                                                                                                                                                                                       |
| ---------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| 02/12/2026 | Versión vigente al MVP (PR #15): volúmenes y cobertura del snapshot, cohorte sintética 60/7/30, uso en extractor y evaluación; §7 con condiciones del sitio, uso pedagógico del TP y limitación de `Final/`. |


