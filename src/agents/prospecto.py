"""Herramienta `consultar_prospecto` del agente del paciente (T1 en docs/AGENTE_PACIENTE.md).

Devuelve una sección del prospecto (la ficha de la sustancia en el vademécum) de una
medicación **vigente del paciente de la sesión**. El LLM elige `medicacion_id` y `seccion`.
El control de acceso está en el código: si el id no es de una medicación vigente de este
paciente, el error es el mismo que si no existiera, así no se filtra nada de otros pacientes (D-19).

Secciones (columnas de `sustancias` en Final/vademecum_graph.db):
    para_que_sirve      accion_therapeutica + indicaciones
    como_tomarlo        solo las frases de dosificacion y precauciones sobre cómo tomarlo
                        (comidas, tragar entero, con agua, disolver, postura...) y la
                        presentación del producto (comprimido, jarabe, inyectable...) (P-10, P-12).
                        Nunca la dosificación entera, y las dosis y frecuencias que queden en
                        esas frases salen tapadas como [dosis] y [frecuencia] (P-4, B2)
    efectos_adversos    reacciones_adversas
    precauciones, interacciones, contraindicaciones   (misma columna)

Uso:
    lector = LectorVademecum()                   # base del grafo, solo lectura
    consultar_prospecto(session, sesion, "med:3", "como_tomarlo", lector)
"""
import re
import sqlite3
import unicodedata
from contextlib import closing
from pathlib import Path

from sqlmodel import Session

from src.agents.contexto_paciente import SesionPaciente
from src.config import GRAPH_DB_PATH
from src.treatment.models import EstadoMedicacion, Medicacion

SECCIONES: dict[str, tuple[str, ...]] = {
    "para_que_sirve": ("accion_therapeutica", "indicaciones"),
    "como_tomarlo": ("dosificacion", "precauciones"),
    "efectos_adversos": ("reacciones_adversas",),
    "precauciones": ("precauciones",),
    "interacciones": ("interacciones",),
    "contraindicaciones": ("contraindicaciones",),
}

# Por encima de este largo el texto se corta y se avisa con `truncado` (p95 de precauciones:
# ~1.800 caracteres; máximo: ~12.900).
MAX_CARACTERES = 4000


class ConsultaInvalida(Exception):
    """Pedido que la herramienta rechaza. El mensaje es para el modelo (va en el tool_result)."""


def _plano(texto: str) -> str:
    """Minúsculas y sin tildes, para comparar."""
    return unicodedata.normalize("NFKD", texto or "").encode("ascii", "ignore").decode().lower()


# --------------------------------------------------------------------------------------
# Cómo tomarlo (P-10, P-12): frases sobre el modo de toma
# --------------------------------------------------------------------------------------
# Revisado contra la base real (ver tests/agents/test_prospecto.py y docs/AGENTE_PACIENTE.md).

# Relación con las comidas. En dosificacion y precauciones, nombrar la comida casi siempre es
# para decir cómo tomarlo.
_COMIDA = re.compile(
    r"\b(?:comidas?|alimentos?|ayunas?|ayuno|desayun\w*|almuerz\w*|almorzar|cenas?|cenar|merienda"
    r"|comer|estomago vacio|lacteos?|(?:con|sin|junto con) (?:la |un vaso de )?leche)\b"
)
# Cómo se toma o se aplica: tragar, partir, con agua, disolver, agitar, debajo de la lengua, postura.
_ADMINISTRACION = re.compile(
    r"\b(?:tragar\w*|traguen|deglut\w*|enter[oa]s|masticar\w*|masticad[oa]s?|mastiquen?"
    r"|triturar\w*|triturad[oa]s?|machacar\w*|partirse|partirl[oa]s?|partid[oa]s?|(?:no|sin) partir|moler"
    r"|disolver\w*|disuelv\w*|disuelt[oa]s?|dispersar\w*|diluir\w*|diluid[oa]s?|diluya\w*"
    r"|mezclar\w*|mezclad[oa]s?|espolvorear|agitar\w*|sublingual|debajo de la lengua|bajo la lengua"
    r"|(?:un |medio |1 )?vaso (?:lleno |grande )?de (?:agua|liquido)"
    r"|(?:con|abundante|suficiente|poca|un poco de) (?:agua|liquidos?)"
    r"|erguid[oa]|posicion (?:erguida|vertical|sentada)|no (?:debe |deben )?(?:acostarse|recostarse)"
    r"|sitio de (?:la )?(?:inyeccion|aplicacion)|rotar (?:el|los) sitios?)\b"
)
_NO_ES_MODO_DE_TOMA = re.compile(
    r"\bleche (?:materna|humana)\b|\ben la leche\b|\blacta(?:ncia|ntes?|cion)\b|\bamamant"
    r"|\balimentacion (?:parenteral|enteral)\b|\bricos? en\b|\balto contenido\b|\bfortificad"
    r"|\bfuentes? dieteticas?\b|\bconservacion de alimentos\b"
    r"|\b(?:glucosa|glucemia|glicemia)\b.*\bayun"  # análisis de laboratorio, no la toma
    r"|\bretencion de (?:agua|liquidos?)\b|\bcontacto con (?:la piel|los ojos|las mucosas)\b"
)
# Vías inyectables. Si el producto no es inyectable, esas frases no le corresponden.
_PARENTERAL = re.compile(
    r"\b(?:intravenos\w*|endovenos\w*|intramuscular\w*|subcutane\w*|infusion|perfusion|venoclisis"
    r"|solucion fisiologica|dextrosa|inyectables?|ampollas?|parenteral\w*)\b"
)
_PARENTERAL_SIGLAS = re.compile(r"\b(?:IV|EV|IM|SC)\b")  # sobre el texto original (mayúsculas)
_ORAL = re.compile(r"\b(?:oral|boca|comprimid\w*|capsulas?|jarabe|tragar\w*)\b")

# Corta en ". " o "; " seguido de mayúscula o paréntesis (no corta "5 mg. por día" ni "1er. día").
_CORTE = re.compile(r"(?<=[.;])\s+(?=[A-ZÁÉÍÓÚÑ¿(])")


def frases_modo_de_toma(texto: str | None, incluir_inyectables: bool = True) -> list[str]:
    """Frases del texto que dicen cómo tomar o aplicar el medicamento.

    Con `incluir_inyectables=False` se descartan las que solo hablan de una vía inyectable.
    """
    frases = []
    for frase in _CORTE.split(texto or ""):
        frase = frase.strip()
        plano = _plano(frase)
        if not frase or not (_COMIDA.search(plano) or _ADMINISTRACION.search(plano)):
            continue
        if _NO_ES_MODO_DE_TOMA.search(plano):
            continue
        es_inyectable = _PARENTERAL.search(plano) or _PARENTERAL_SIGLAS.search(frase)
        if not incluir_inyectables and es_inyectable and not _ORAL.search(plano):
            continue
        frases.append(frase)
    return frases


# --------------------------------------------------------------------------------------
# Dosis tapadas (P-4, B2)
# --------------------------------------------------------------------------------------
# Las frases sobre cómo tomarlo suelen traer la dosis general ("Adultos: 400mg tres veces al
# día, junto con las comidas"). Descartarlas perdería el modo de toma, así que se tapan la
# cantidad y la frecuencia, y el resto queda: "Adultos: [dosis] [frecuencia], junto con las
# comidas". La dosis y los horarios del paciente salen del esquema, no del prospecto.
# En la base real, 175 de las 421 frases (158 de las 339 sustancias) traen alguna.
TAPA_DOSIS = "[dosis]"
TAPA_FRECUENCIA = "[frecuencia]"

_NUM = r"\d+(?:[.,]\d+)?(?:\s*1/2)?"
_RANGO = rf"{_NUM}(?:\s*(?:a|-|y|o)\s*{_NUM})*(?:\s+millones de)?"
_NUM_PALABRA = r"(?:una|un|dos|tres|cuatro|cinco|seis|media|medio)"
_UNIDAD = (
    r"(?:mg|g|gr|grs|gramos?|miligramos?|mcg|ug|microgramos?|ml|mililitros?|ui|u|unidades|meq|mmol"
    r"|gotas?|comprimidos?|comp|capsulas?|caps|grageas?|tabletas?|sobres?|cucharad\w*|ampollas?"
    r"|disparos?|puffs?|inhalaciones|aplicaciones|tomas|dosis)"
)
_UNIDAD_CONTABLE = r"(?:gotas?|comprimidos?|capsulas?|grageas?|tabletas?|sobres?|cucharad\w*|tomas)"
_POR = r"(?:\s*/\s*(?:kg|m2|dias?|d|horas?|h|semanas?)\b)*"
# Un volumen de agua para disolver o tragar no es una dosis ("50 mililitros de agua").
_NO_ES_DOSIS = r"(?!\s+de\s+(?:agua|liquido))"
_CANTIDAD = re.compile(
    rf"\b(?:{_RANGO}\s*{_UNIDAD}|{_NUM_PALABRA}\s+{_UNIDAD_CONTABLE}){_POR}\b{_NO_ES_DOSIS}"
)
_FRECUENCIA = re.compile(
    rf"\b(?:(?:{_RANGO}|{_NUM_PALABRA}|una sola)\s+(?:veces|vez)\s+(?:(?:al|por|a la|cada)\s+)?(?:dia|semana|mes)"
    rf"|cada\s+{_RANGO}\s*(?:horas?|hs|h|dias?|semanas?))\b"
)
_TAPAS_REPETIDAS = re.compile(r"\[dosis\](?:\s*\(\[dosis\]\)|\s+(?:a|o|y)\s+\[dosis\])+")


def _plano_alineado(texto: str) -> str:
    """Como `_plano`, pero con un carácter por carácter, para usar las posiciones en el original."""
    return "".join(p if len(p := _plano(c)) == 1 else ("u" if c in "µμ" else "?") for c in texto)


def tapar_dosis(frase: str) -> str:
    """Reemplaza cantidades por [dosis] y frecuencias por [frecuencia]."""
    for patron, tapa in ((_CANTIDAD, TAPA_DOSIS), (_FRECUENCIA, TAPA_FRECUENCIA)):
        tramos = [m.span() for m in patron.finditer(_plano_alineado(frase))]
        for inicio, fin in reversed(tramos):
            frase = frase[:inicio] + tapa + frase[fin:]
    return _TAPAS_REPETIDAS.sub(TAPA_DOSIS, frase)


# --------------------------------------------------------------------------------------
# Presentación del producto (P-12)
# --------------------------------------------------------------------------------------
# Se busca en nombre, presentacion, composicion y descripcion del producto, que usan
# abreviaturas ("Comp. Rec. x 30", "Susp.", "F.Amp."). Puede salir más de una forma
# (p. ej. un producto con comprimidos y jarabe): el agente usa la unidad del esquema.
_FORMAS = [
    ("comprimido", r"comprimid\w*|comp|grageas?|tabletas?|tabs?"),
    ("cápsula", r"capsulas?|caps"),
    ("pastilla para chupar", r"caramelos?|(?:pastillas?|comprimidos?) para chupar"),
    ("líquido para tomar", r"jarabes?|jbe|suspension(?:es)? oral\w*|susp|solucion(?:es)? oral\w*|sol oral|oral sol|oral susp|suspension pediatrica|suspension extemporanea|elixir"
                           r"|sobres?|polvo para (?:preparar )?(?:suspension|solucion) oral|granulado|bebibles?"),
    ("gotas", r"gotas|gotero|got"),
    ("inyectable", r"inyectables?|iny|ampollas?|amp|frascos? ampollas?|f amp|fco amp|jeringas?|prellenadas?"
                   r"|lapiceras?|plumas? prellenadas?|vial(?:es)?|cartuchos?|autoinyector(?:es)?|inyector(?:es)?|jer|prell"),
    ("gotas para los ojos", r"colirios?|oftalmic\w*|oft"),
    ("gotas para los oídos", r"otic[oa]s?"),
    ("nasal", r"(?:spray|aerosol|gotas|solucion|gel|uso|via|pulverizador|nebulizador) nasal(?:es)?"),
    ("inhalador", r"inhalador\w*|inhalatori\w*|inhalacion|para inhalar|aerosol(?:es)? (?:de uso )?(?:bucal|bronquial)(?:es)?|p inhalar|nebulizable|para nebulizar"),
    ("spray", r"spray|aerosol(?:es)?|aer"),
    ("de uso en la piel", r"cremas?|gel|pomadas?|unguentos?|ung|lociones|locion|derm|dermic\w*|champu|shampoo|shamp"
                         r"|(?:solucion|uso|aplicacion) topic[oa](?! oftalm)"),
    ("parche", r"parches?|transdermic\w*"),
    ("supositorio", r"supositorios?|sup"),
    ("vaginal", r"ovulos?|ov|vaginal(?:es)?"),
]
_PARTICULARIDADES = [
    ("masticable", r"masticables?|mast"),
    ("efervescente", r"efervescentes?|efer|eferv"),
    ("sublingual", r"sublingual(?:es)?|subl"),
    ("se deshace en la boca", r"bucodispersables?|orodispersables?|dispersables?|disp|dispers"),
    ("liberación prolongada", r"liberacion (?:prolongada|modificada|controlada|extendida|sostenida)"
                              r"|retard|lp|xr"),
]
_FORMAS_RE = [(e, re.compile(rf"\b(?:{p})\b")) for e, p in _FORMAS]
_PARTICULARIDADES_RE = [(e, re.compile(rf"\b(?:{p})\b")) for e, p in _PARTICULARIDADES]
_NO_ALNUM = re.compile(r"[^a-z0-9]+")


def presentacion_del_producto(producto: dict[str, str] | None) -> dict:
    """Formas farmacéuticas y particularidades del producto, sin cantidades ni dosis."""
    texto = " ".join((producto or {}).get(c) or "" for c in ("nombre_producto", "presentacion", "composicion", "descripcion"))
    plano = _NO_ALNUM.sub(" ", _plano(texto)).replace("blanco crema", "").replace("color crema", "")
    formas = [e for e, r in _FORMAS_RE if r.search(plano)]
    if "gotas" in formas and {"gotas para los ojos", "gotas para los oídos", "nasal"} & set(formas):
        formas.remove("gotas")  # las gotas ya están dichas con su uso
    if "spray" in formas and {"nasal", "inhalador"} & set(formas):
        formas.remove("spray")  # ídem: spray nasal, aerosol para inhalar
    if not formas:
        return {"estado": "sin_informacion"}
    return {"formas": formas, "particularidades": [e for e, r in _PARTICULARIDADES_RE if r.search(plano)]}


# --------------------------------------------------------------------------------------
# Lectura del vademécum
# --------------------------------------------------------------------------------------

class LectorVademecum:
    """Lee fichas de sustancias y datos de productos de la base del grafo, en solo lectura."""

    _COLUMNAS = {c for cols in SECCIONES.values() for c in cols}

    def __init__(self, db_path: str | Path | None = None):
        ruta = Path(db_path) if db_path else GRAPH_DB_PATH
        if not ruta.exists():
            raise FileNotFoundError(f"No existe la base del vademécum en {ruta}. Ver README (make graph).")
        self.ruta = ruta  # la usa también verificar_medicamento_externo (misma base)
        self._uri = f"{ruta.resolve().as_uri()}?mode=ro"

    def _fila(self, sql: str, params: tuple, columnas: tuple[str, ...]) -> dict[str, str] | None:
        with closing(sqlite3.connect(self._uri, uri=True)) as con:
            fila = con.execute(sql, params).fetchone()
        return None if fila is None else dict(zip(columnas, (v or "" for v in fila)))

    def ficha(self, sustancia: str, columnas: tuple[str, ...]) -> dict[str, str] | None:
        """{columna: texto} de la sustancia, o None si no tiene ficha."""
        if not set(columnas) <= self._COLUMNAS:  # los nombres de columna van al SQL: solo los conocidos
            raise ValueError(f"Columnas no permitidas: {set(columnas) - self._COLUMNAS}")
        sql = f"SELECT {', '.join(columnas)} FROM sustancias WHERE nombre = ? COLLATE NOCASE"
        return self._fila(sql, (sustancia,), columnas)

    def producto(self, producto_ref: str) -> dict[str, str] | None:
        """Nombre, presentación, composición y descripción del producto, o None."""
        columnas = ("nombre_producto", "presentacion", "composicion", "descripcion")
        sql = f"SELECT {', '.join(columnas)} FROM productos WHERE producto_ref = ?"
        return self._fila(sql, ((producto_ref or "").strip().lower(),), columnas)


# --------------------------------------------------------------------------------------
# Herramienta
# --------------------------------------------------------------------------------------

_ID = re.compile(r"^med:(\d+)$")


def _medicacion_de_la_sesion(session: Session, sesion: SesionPaciente, medicacion_id: str) -> Medicacion:
    m = _ID.match((medicacion_id or "").strip())
    med = session.get(Medicacion, int(m.group(1))) if m else None
    if med is None or med.paciente_id != sesion.paciente_id or med.estado != EstadoMedicacion.VIGENTE:
        raise ConsultaInvalida(
            f"{medicacion_id!r} no es una medicación vigente de este paciente. "
            "Usá un id de `medicacion_vigente` del esquema (por ejemplo, med:1)."
        )
    return med


def texto_de_seccion(seccion: str, ficha: dict[str, str], incluir_inyectables: bool = True) -> str:
    """Texto de la sección a partir de la ficha de la sustancia."""
    if seccion == "como_tomarlo":
        frases: list[str] = []
        for columna in SECCIONES[seccion]:
            nuevas = [tapar_dosis(f) for f in frases_modo_de_toma(ficha.get(columna), incluir_inyectables)]
            frases += [f for f in nuevas if f not in frases]
        return " ".join(frases)
    return "\n".join(t.strip() for c in SECCIONES[seccion] if (t := (ficha.get(c) or "").strip()))


def consultar_prospecto(
    session: Session, sesion: SesionPaciente, medicacion_id: str, seccion: str, lector: LectorVademecum
) -> dict:
    """Sección del prospecto de una medicación vigente del paciente de la sesión.

    Devuelve un dict JSON-serializable con una entrada por principio activo. `estado` es
    "sin_informacion" si ningún principio activo tiene texto para esa sección. En
    `como_tomarlo` agrega la presentación del producto.
    """
    if seccion not in SECCIONES:
        raise ConsultaInvalida(f"Sección {seccion!r} inválida. Opciones: {', '.join(SECCIONES)}.")
    med = _medicacion_de_la_sesion(session, sesion, medicacion_id)

    presentacion = None
    incluir_inyectables = True
    if seccion == "como_tomarlo":
        presentacion = presentacion_del_producto(lector.producto(med.producto_ref))
        # Si se sabe que el producto no es inyectable, las frases de vías inyectables sobran.
        incluir_inyectables = "inyectable" in presentacion.get("formas", ["inyectable"])

    principios = []
    for sustancia in med.principios_activos or []:
        ficha = lector.ficha(sustancia, SECCIONES[seccion])
        texto = texto_de_seccion(seccion, ficha, incluir_inyectables) if ficha else ""
        if not texto:
            principios.append({"principio_activo": sustancia, "estado": "sin_informacion"})
            continue
        entrada = {"principio_activo": sustancia, "estado": "ok", "texto": texto[:MAX_CARACTERES]}
        if len(texto) > MAX_CARACTERES:
            entrada["truncado"] = True
        principios.append(entrada)

    resultado = {
        "estado": "ok" if any(p["estado"] == "ok" for p in principios) else "sin_informacion",
        "medicacion_id": f"med:{med.id}",
        "medicamento": med.producto_nombre,
        "seccion": seccion,
    }
    if presentacion is not None:
        resultado["presentacion"] = presentacion
    resultado["principios_activos"] = principios
    return resultado


# Definición de la herramienta (name / description / input_schema). El loop la pasa al formato
# OpenAI con src.llm.herramientas.a_formato_openai (D-27). Fija: no cambia por paciente.
HERRAMIENTA = {
    "name": "consultar_prospecto",
    "description": (
        "Devuelve una sección del prospecto oficial de un medicamento del esquema del paciente, "
        "con un texto por principio activo. Usala antes de responder cualquier pregunta sobre "
        "el prospecto. `como_tomarlo` no trae la dosis (aparece tapada como [dosis] y [frecuencia]): "
        "trae la presentación del producto "
        "(comprimido, jarabe, inyectable...) y las frases sobre cómo tomarlo (con o sin comida, "
        "tragar entero, con agua, disolver, postura); consultala cuando el esquema no lo indica. "
        "Si devuelve estado \"sin_informacion\", el prospecto no dice nada sobre eso."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "medicacion_id": {
                "type": "string",
                "description": "Id de la medicación en `medicacion_vigente` del esquema, por ejemplo \"med:1\".",
            },
            "seccion": {"type": "string", "enum": list(SECCIONES)},
        },
        "required": ["medicacion_id", "seccion"],
        "additionalProperties": False,
    },
    "strict": True,
}
