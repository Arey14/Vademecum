# Etiquetado F2: ¿las interacciones del grafo son ciertas?

**Para qué.** El agente avisa de interacciones a partir de la tabla `sustancia_interaccion` del grafo (19.087 aristas). El 75 % de esas aristas no sale de un texto que nombre a las dos sustancias: sale de propagar una interacción por clase terapéutica (HALLAZGOS H-06). Nunca medimos cuántas son ciertas. Con 100 aristas revisadas a mano tenemos una estimación con su intervalo de confianza para la slide de limitaciones.

**Cuánto lleva.** Son unos 40–60 minutos para las 100 filas, o menos si se reparten entre dos o tres personas.

## Cómo

1. Abrí `data/etiquetado/F2_muestra_interacciones.csv` con Excel o Google Sheets. El separador es `;`.
2. Por cada fila, completá:
   - `etiqueta`: `si`, `no` o `duda`;
   - `revisor`: P1 a P4;
   - `comentario`: opcional, pero útil en los `no`.
3. Guardala **con el mismo nombre y en CSV**.
4. Corré `make f2-precision`. El resultado sale en pantalla, en `data/eval/precision_grafo_*.json` y en `RESULTADOS.md` cuando se corre `make reporte`.

No hay que abrir la base de datos ni buscar nada afuera: la planilla trae lo necesario. La pregunta es solo textual, no clínica:

> **¿El texto del prospecto respalda que estas dos sustancias interactúan (o que no conviene combinarlas)?**

## Columnas

| Columna | Qué es |
|---|---|
| `tipo` | Cómo se generó la arista: `directa` (el texto nombra al destino), `clase` (el texto nombra una clase y se propagó a todas las sustancias de esa clase) o `contraindicacion` |
| `origen`, `destino` | Las dos sustancias de la arista |
| `clase_declarada` | Solo en `clase`: la clase por la que se propagó |
| `accion_terapeutica_destino` | Qué es el destino según su monografía, para chequear que de verdad pertenezca a esa clase |
| `detalle` | Lo que guardó el pipeline. Ojo: son los primeros ~300 caracteres del texto, no necesariamente la oración que justifica la arista (H-06) |
| `evidencia_en_origen` | Oraciones de la monografía del origen (interacciones y contraindicaciones) que nombran al destino. Si no lo nombra y la arista es por clase, las que nombran la clase |
| `evidencia_en_destino` | Oraciones de la monografía del destino que nombran al origen |

## Criterio

**`si`** cuando alguna oración de evidencia dice que combinar las dos cosas produce un efecto o pide precaución. Por ejemplo:

- *"La indicación conjunta con quinidina puede producir un incremento de los niveles plasmáticos de digoxina"* para Digoxina → Quinidina.
- En una arista de **clase**, la oración nombra la clase, por ejemplo *"El uso con AINE puede aumentar el riesgo de úlcera"*, **y** el destino realmente pertenece a esa clase según `accion_terapeutica_destino`, por ejemplo Piroxicam, que es un AINE.

**`no`** en cualquiera de estos casos:

- **Negación:** el texto dice que **no** hay interacción. Por ejemplo, *"no existen interacciones medicamentosas de significación clínica"*.
- **Clase equivocada:** el destino no pertenece a la clase. Por ejemplo, un corticoide propagado como "AINE"; Metilprednisolona es *antiinflamatorio; inmunosupresor*, pero no es un AINE.
- **Sin respaldo:** ninguna oración menciona al destino ni a su clase, y el `detalle` tampoco.
- **Contraindicación sin relación:** la contraindicación habla de otra cosa (una enfermedad o la hipersensibilidad) y no del destino.

**`duda`** cuando no te alcanza el texto para decidir. Por ejemplo, cuando la clase es ambigua ("antibióticos" y el destino es un antiséptico), o cuando la oración está cortada. Las `duda` se informan aparte y no cuentan para la precisión.

No juzgues si la interacción es clínicamente importante: esa es la severidad, F3, que no es parte de esto. Solo juzgá si el texto la respalda.

## Qué se calcula

- **Precisión por tipo:** `si / (si + no)`, con un intervalo de Wilson al 95 %.
- **Precisión del grafo:** el promedio ponderado por el tamaño real de cada tipo:
  - 14.238 de clase;
  - 4.614 directas;
  - 235 de contraindicación.

  La muestra tiene 40 / 40 / 20 a propósito, para que los tipos chicos también tengan un número. Por eso el total se pondera.
- **Aristas correctas estimadas:** la precisión del grafo × 19.087.

La muestra es fija (semilla 2026). Si hay que rehacerla, `make f2-muestra FORZAR=1` pisa la planilla **y se pierden las etiquetas**.
