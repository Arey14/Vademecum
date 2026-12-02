import json
import re
import sqlite3
from contextlib import closing
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
from sqlmodel import Session

from src.agents import prospecto
from src.agents.contexto_paciente import abrir_sesion_paciente
from src.agents.prospecto import (
    HERRAMIENTA, SECCIONES, ConsultaInvalida, LectorVademecum, consultar_prospecto, frases_modo_de_toma,
    presentacion_del_producto, tapar_dosis, texto_de_seccion,
)
from src.config import GRAPH_DB_PATH
from src.treatment import pacientes as pac
from src.treatment import service
from src.treatment.db import get_engine, init_db
from src.treatment.models import TipoPauta
from src.treatment.schemas import MedicacionInput
from src.treatment.service import ProductoResuelto

BA = ZoneInfo("America/Argentina/Buenos_Aires")
INICIO = datetime(2026, 11, 10, 8, 0, tzinfo=BA)

ALENDRONATO_DOSIS = (
    "Por la mañana en ayunas (30 a 60 minutos antes del desayuno) se aconseja una dosis de 5mg o como "
    "alternativa 2 horas y media después de la ingestión (desayuno, almuerzo o cena)."
)
ALENDRONATO_TAPADO = ALENDRONATO_DOSIS.replace("5mg", "[dosis]")
RISEDRONATO_POSTURA = (
    "Se aconseja administrar el comprimido en posición de pie y con abundante líquido, y los pacientes "
    "no deben acostarse durante los 30 minutos posteriores a la toma del fármaco."
)
VIA_IV = "Por vía intravenosa: en infusión continua, 600mg diluidos en solución fisiológica (100-250ml)."


# --- Frases sobre cómo tomarlo --------------------------------------------------------

@pytest.mark.parametrize("frase", [
    # comidas
    ALENDRONATO_DOSIS,
    "Los comprimidos pueden tomarse con o sin alimentos.",
    "Adultos: 1g cuatro veces por día con el estómago vacío.",
    "Tomar los comprimidos después de las comidas.",
    "No masticar ni triturar los comprimidos y no tomar con leche ni antiácidos.",
    "La administración del fármaco puede realizarse independientemente de la ingestión de los alimentos.",
    # administración y postura
    RISEDRONATO_POSTURA,
    "Las cápsulas deben tragarse enteras.",
    "No se deben abrir, triturar, disolver ni masticar.",
    "Para pacientes con dificultad para tragar, el comprimido se puede triturar y mezclar con agua.",
    "Agitar antes de usar.",
    "No enjuagarse la boca con agua en forma inmediata después de usar el medicamento.",
])
def test_toma_frases_sobre_como_tomarlo(frase):
    assert frases_modo_de_toma(frase) == [frase]


@pytest.mark.parametrize("frase", [
    "La dosis usual diaria varía de 10 a 40mg en todas las indicaciones.",
    "A partir del tercer día, 20mg por día.",
    "Se excreta en la leche materna; no se recomienda durante la lactancia.",
    "Evitar la excesiva ingestión de alimentos ricos en potasio.",
    "Se deben evaluar los niveles de glucosa en plasma en ayunas antes y durante el tratamiento.",
    "Es ampliamente usado en la conservación de alimentos.",
    "Evitar la ingestión de bebidas alcohólicas.",
    "Evitar el contacto con los ojos, y si ocurriera enjuagar profusamente con agua.",
    "En pocas ocasiones ha provocado retención de líquidos y edema.",
])
def test_descarta_frases_que_no_dicen_como_tomarlo(frase):
    assert frases_modo_de_toma(frase) == []


def test_frases_de_vias_inyectables_solo_si_el_producto_es_inyectable():
    mixta = "Vía oral: con las comidas; vía IV: diluida en dextrosa."
    texto = f"{VIA_IV} {mixta}"
    assert frases_modo_de_toma(texto) == [VIA_IV, mixta]
    assert frases_modo_de_toma(texto, incluir_inyectables=False) == [mixta]  # la mixta habla de la vía oral


def test_separa_frases_sin_cortar_abreviaturas():
    texto = "1er. día: 8 a 12mg. Tomar con las comidas. Mantenimiento: 1mg/día."
    assert frases_modo_de_toma(texto) == ["Tomar con las comidas."]


# --- Dosis tapadas (P-4, B2) --------------------------------------------------------

@pytest.mark.parametrize("frase, tapada", [
    (ALENDRONATO_DOSIS, ALENDRONATO_TAPADO),
    ("Adultos: 10mg, 30 minutos antes de cada comida y al acostarse, hasta 4 veces por día.",
     "Adultos: [dosis], 30 minutos antes de cada comida y al acostarse, hasta [frecuencia]."),
    ("Adultos: 400mg tres veces al día, junto con las comidas.",
     "Adultos: [dosis] [frecuencia], junto con las comidas."),
    ("Adultos: de 30 a 300mg/día, preferentemente con las comidas.",
     "Adultos: de [dosis], preferentemente con las comidas."),
    ("Tomar un comprimido cada 8 horas con agua.", "Tomar [dosis] [frecuencia] con agua."),
    ("Tomar 1 a 2 cápsulas con abundante líquido.", "Tomar [dosis] con abundante líquido."),
    ("Por vía oral 100mg 1 vez por día, preferentemente antes de la primera comida del día.",
     "Por vía oral [dosis] [frecuencia], preferentemente antes de la primera comida del día."),
    ("Oral, inicialmente 2,16g (20mEq) tres veces al día o 1,62g (15mEq) con las comidas.",
     "Oral, inicialmente [dosis] [frecuencia] o [dosis] con las comidas."),
    ("En dosis de 2-3 gramos por día dividida en 2 ó 3 tomas, con las comidas.",
     "En dosis de [dosis] por día dividida en [dosis], con las comidas."),
    ("Las formas orales se administran mejor en 3 o 4 dosis diarias, después de las comidas.",
     "Las formas orales se administran mejor en [dosis] diarias, después de las comidas."),
    ("Se aconsejan 3300U con cada comida.", "Se aconsejan [dosis] con cada comida."),
    ("Dosis usual: 20 gotas 3 veces por día, antes de las comidas.",
     "Dosis usual: [dosis] [frecuencia], antes de las comidas."),
])
def test_tapa_dosis_y_frecuencias(frase, tapada):
    assert tapar_dosis(frase) == tapada


@pytest.mark.parametrize("frase", [
    RISEDRONATO_POSTURA,
    "Administrar 1 hora antes o 2 horas después de las comidas.",
    "Si el paciente no puede tragar el comprimido, este puede dispersarse en 50 mililitros de agua.",
    "Se recomienda beber aproximadamente 240ml de agua con cada dosis.",
    "Niños mayores de 12 años: tragar entero, sin masticar.",
    "Tragar el comprimido entero con un vaso de agua.",
])
def test_no_tapa_tiempos_edades_ni_agua(frase):
    assert tapar_dosis(frase) == frase


# --- Presentación del producto --------------------------------------------------------

def _prod(presentacion="", descripcion="", nombre="X", composicion=""):
    return {"nombre_producto": nombre, "presentacion": presentacion, "composicion": composicion,
            "descripcion": descripcion}


@pytest.mark.parametrize("producto, formas, particularidades", [
    (_prod("Envases conteniendo 4 y 8 comprimidos."), ["comprimido"], []),
    (_prod(descripcion="Vonoprazan. Antiulceroso. 10mg Comp. Rec. x 30."), ["comprimido"], []),
    (_prod("Comprimidos: envase con 20. Jarabe: envase con 100ml."), ["comprimido", "líquido para tomar"], []),
    (_prod(descripcion="Ibuprofeno. 2% Susp. x 90ml."), ["líquido para tomar"], []),
    (_prod(descripcion="Fondaparinux. 2.5mg /0.5ml Jer. Prell. x 2."), ["inyectable"], []),
    (_prod("Solución oftálmica estéril: Frasco gotero con 15 ml."), ["gotas para los ojos"], []),
    (_prod("Envase conteniendo 24 comprimidos masticables."), ["comprimido"], ["masticable"]),
    (_prod("Envases con 30 comprimidos recubiertos de liberación prolongada."), ["comprimido"], ["liberación prolongada"]),
    (_prod("Envases con 10 comprimidos sublinguales."), ["comprimido"], ["sublingual"]),
    (_prod("Envases conteniendo 9 caramelos."), ["pastilla para chupar"], []),
    # Falsos positivos de la descripción farmacológica
    (_prod("Envases con 10 comprimidos.", "Analgésico, descongestivo nasal."), ["comprimido"], []),
    (_prod("Envases con 20 comprimidos.", "Inh. selectivo bomba de protones."), ["comprimido"], []),
    (_prod(composicion="Polvo para suspensión oral de color blanco crema."), ["líquido para tomar"], []),
])
def test_presentacion(producto, formas, particularidades):
    assert presentacion_del_producto(producto) == {"formas": formas, "particularidades": particularidades}


@pytest.mark.parametrize("producto", [None, _prod("Envase conteniendo 15 g.", "Antimicótico.")])
def test_presentacion_sin_informacion(producto):
    assert presentacion_del_producto(producto) == {"estado": "sin_informacion"}


# --- Herramienta ----------------------------------------------------------------------

@pytest.fixture()
def lector(tmp_path):
    ruta = tmp_path / "g.db"
    con = sqlite3.connect(ruta)
    con.executescript(
        "CREATE TABLE sustancias (nombre TEXT UNIQUE, accion_therapeutica TEXT, indicaciones TEXT, "
        "dosificacion TEXT, reacciones_adversas TEXT, precauciones TEXT, interacciones TEXT, "
        "contraindicaciones TEXT);"
        "CREATE TABLE productos (producto_ref TEXT UNIQUE, nombre_producto TEXT, presentacion TEXT, "
        "composicion TEXT, descripcion TEXT);"
    )
    con.executemany(
        "INSERT INTO sustancias VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        [
            ("Alendronato", "Antiosteoporótico.", "Osteoporosis.", ALENDRONATO_DOSIS,
             "Dispepsia.", "Permanecer erguido 30 minutos. No tomar con leche. Controlar la calcemia.", "", ""),
            ("Enalapril", "Antihipertensivo.", "Hipertensión.", "Dosis usual: 10 a 40mg/día.",
             "Tos.", "Controlar la presión.", "", ""),
            ("Hidroclorotiazida", "Diurético.", "", "Tomar por la mañana con el desayuno.", "", "", "", ""),
            ("Tioctico", "", "", f"Vía oral: con las comidas. {VIA_IV}", "", "", "", ""),
            ("Largo", "", "", "", "x" * (prospecto.MAX_CARACTERES + 10), "", "", ""),
        ],
    )
    con.executemany(
        "INSERT INTO productos VALUES (?, ?, ?, ?, ?)",
        [
            ("alenato", "ALENATO 70", "Envases conteniendo 4 comprimidos.", "", ""),
            ("tioctico_comp", "TIOCTAN", "Envases con 30 comprimidos.", "", ""),
            ("tioctico_iny", "TIOCTAN IV", "Envase con 5 ampollas.", "", ""),
        ],
    )
    con.commit()
    con.close()
    return LectorVademecum(ruta)


CATALOGO = {
    "alenato": ProductoResuelto("ALENATO 70", ["Alendronato"]),
    "enalapril": ProductoResuelto("ENALAPRIL 10", ["Enalapril"]),
    "combo": ProductoResuelto("ENALAPRIL D", ["Enalapril", "Hidroclorotiazida"]),
    "tioctico_comp": ProductoResuelto("TIOCTAN", ["Tioctico"]),
    "tioctico_iny": ProductoResuelto("TIOCTAN IV", ["Tioctico"]),
    "sin_ficha": ProductoResuelto("HIERBAS", ["Bauhinia candicans"]),
    "sin_principio": ProductoResuelto("CREMA", []),
    "largo": ProductoResuelto("LARGO", ["Largo"]),
}


@pytest.fixture()
def datos(tmp_path):
    with Session(init_db(get_engine(tmp_path / "t.db"))) as s:
        medico = pac.registrar_medico(s, "Dra. Pérez")
        ana = pac.registrar_paciente(s, medico, "Ana")
        beto = pac.registrar_paciente(s, medico, "Beto")

        def indicar(paciente, ref):
            data = MedicacionInput(paciente_id=paciente.id, producto_ref=ref, dosis_cantidad=1,
                                   dosis_unidad="comprimido", tipo_pauta=TipoPauta.HORARIOS_FIJOS,
                                   horarios_fijos=["08:00"], inicio=INICIO)
            return f"med:{service.indicar_medicacion(s, medico, data, CATALOGO.__getitem__, ahora=INICIO).id}"

        ids = {ref: indicar(ana, ref) for ref in CATALOGO}
        ids["de_beto"] = indicar(beto, "alenato")
        ids["suspendida"] = indicar(ana, "enalapril")
        service.suspender_medicacion(s, medico, int(ids["suspendida"].split(":")[1]), ahora=INICIO)
        yield s, abrir_sesion_paciente(s, ana.id), ids


def test_como_tomarlo_trae_presentacion_y_modo_de_toma(datos, lector):
    s, sesion, ids = datos
    r = consultar_prospecto(s, sesion, ids["alenato"], "como_tomarlo", lector)
    json.dumps(r)  # va al tool_result
    assert r["estado"] == "ok" and r["medicamento"] == "ALENATO 70"
    assert r["presentacion"] == {"formas": ["comprimido"], "particularidades": []}
    assert r["principios_activos"][0]["texto"] == (
        f"{ALENDRONATO_TAPADO} Permanecer erguido 30 minutos. No tomar con leche."
    )


def test_como_tomarlo_sin_frases_es_sin_informacion(datos, lector):
    s, sesion, ids = datos
    r = consultar_prospecto(s, sesion, ids["enalapril"], "como_tomarlo", lector)
    assert r["estado"] == "sin_informacion"
    assert r["presentacion"] == {"estado": "sin_informacion"}  # producto sin datos en el vademécum
    assert r["principios_activos"] == [{"principio_activo": "Enalapril", "estado": "sin_informacion"}]


def test_como_tomarlo_descarta_vias_inyectables_si_el_producto_no_lo_es(datos, lector):
    s, sesion, ids = datos
    comp = consultar_prospecto(s, sesion, ids["tioctico_comp"], "como_tomarlo", lector)
    iny = consultar_prospecto(s, sesion, ids["tioctico_iny"], "como_tomarlo", lector)
    assert comp["principios_activos"][0]["texto"] == "Vía oral: con las comidas."
    assert tapar_dosis(VIA_IV) in iny["principios_activos"][0]["texto"]


def test_otras_secciones_y_varios_principios_activos(datos, lector):
    s, sesion, ids = datos
    r = consultar_prospecto(s, sesion, ids["combo"], "para_que_sirve", lector)
    assert "presentacion" not in r
    assert [p["texto"] for p in r["principios_activos"]] == ["Antihipertensivo.\nHipertensión.", "Diurético."]
    r = consultar_prospecto(s, sesion, ids["combo"], "como_tomarlo", lector)
    assert [p["estado"] for p in r["principios_activos"]] == ["sin_informacion", "ok"]
    assert r["estado"] == "ok"


@pytest.mark.parametrize("ref", ["sin_ficha", "sin_principio"])
def test_sin_ficha_o_sin_principio_activo(datos, lector, ref):
    s, sesion, ids = datos
    assert consultar_prospecto(s, sesion, ids[ref], "efectos_adversos", lector)["estado"] == "sin_informacion"


def test_texto_largo_se_corta_y_avisa(datos, lector):
    s, sesion, ids = datos
    p = consultar_prospecto(s, sesion, ids["largo"], "efectos_adversos", lector)["principios_activos"][0]
    assert len(p["texto"]) == prospecto.MAX_CARACTERES and p["truncado"] is True


@pytest.mark.parametrize("clave", ["de_beto", "suspendida", None, "med:999", "1", "med:abc"])
def test_solo_medicacion_vigente_del_paciente_de_la_sesion(datos, lector, clave):
    s, sesion, ids = datos
    medicacion_id = ids.get(clave, clave)
    with pytest.raises(ConsultaInvalida, match="no es una medicación vigente de este paciente"):
        consultar_prospecto(s, sesion, medicacion_id, "para_que_sirve", lector)


def test_seccion_invalida(datos, lector):
    s, sesion, ids = datos
    with pytest.raises(ConsultaInvalida, match="Sección 'dosificacion' inválida"):
        consultar_prospecto(s, sesion, ids["alenato"], "dosificacion", lector)


def test_lector_rechaza_columnas_desconocidas(lector):
    with pytest.raises(ValueError):
        lector.ficha("Alendronato", ("nombre; DROP TABLE sustancias",))


def test_definicion_de_la_herramienta():
    assert HERRAMIENTA["input_schema"]["properties"]["seccion"]["enum"] == list(SECCIONES)
    assert "dosificacion" not in SECCIONES  # P-4: la dosis general nunca se expone entera
    json.dumps(HERRAMIENTA)


# --- Integración con la base real (ejemplos E5, E6 y E8 del prompt) --------------------

real = pytest.mark.skipif(not GRAPH_DB_PATH.exists(), reason="falta Final/vademecum_graph.db")


def _como_tomarlo_real(sustancia):
    return texto_de_seccion("como_tomarlo", LectorVademecum().ficha(sustancia, SECCIONES["como_tomarlo"]), False)


@real
def test_base_real_alendronato_en_ayunas():
    assert "en ayunas" in _como_tomarlo_real("Alendronato")
    assert presentacion_del_producto(LectorVademecum().producto("pv-8763"))["formas"] == ["comprimido"]


@real
def test_base_real_enalapril_no_dice_como_tomarlo():
    assert LectorVademecum().ficha("Enalapril", ("dosificacion",))["dosificacion"]
    assert _como_tomarlo_real("Enalapril") == ""


@real
def test_base_real_metoclopramida_distingue_adultos_y_ninos():
    texto = _como_tomarlo_real("Metoclopramida")
    assert texto.startswith("Adultos: [dosis], 30 minutos antes de cada comida") and "Dosis pediátricas" in texto
    reliveran = presentacion_del_producto(LectorVademecum().producto("pv-3741"))
    assert reliveran == {"formas": ["comprimido", "gotas", "inyectable"], "particularidades": ["sublingual"]}


@real
def test_base_real_como_tomarlo_nunca_trae_una_dosis():
    """B2: en ninguna sustancia de la base `como_tomarlo` deja pasar una cantidad con su unidad."""
    dosis = re.compile(r"\d\s*(?:mg|mcg|µg|ui|meq|g|gr|gramos?|comprimidos?|c[aá]psulas?|gotas)\b", re.I)
    lector = LectorVademecum()
    with closing(sqlite3.connect(GRAPH_DB_PATH)) as con:
        nombres = [n for (n,) in con.execute("SELECT nombre FROM sustancias")]
    con_dosis = {}
    for nombre in nombres:
        texto = texto_de_seccion("como_tomarlo", lector.ficha(nombre, SECCIONES["como_tomarlo"]))
        if m := dosis.search(texto):
            con_dosis[nombre] = texto[max(0, m.start() - 40):m.end() + 20]
    assert con_dosis == {}
