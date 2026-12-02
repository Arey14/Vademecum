import json
import sqlite3

import pytest
from sqlmodel import Session

from src.agents.contexto_paciente import abrir_sesion_paciente
from src.agents.medicamento_externo import AVISO, HERRAMIENTA, verificar_medicamento_externo
from src.agents.prospecto import ConsultaInvalida
from src.config import GRAPH_DB_PATH
from src.treatment import pacientes as pac
from src.treatment import service
from src.treatment.db import get_engine, init_db
from src.treatment.models import TipoPauta
from src.treatment.schemas import MedicacionInput
from src.treatment.service import ProductoResuelto
from tests.agents.test_prospecto import INICIO

# Base del grafo mínima: lo que leen el buscador y chequear_contra_esquema.
PRODUCTOS = [
    ("pv-ibu", "IBUPROFENO 400", "Lab A", ["Ibuprofeno"]),
    ("pv-gel", "ACTRON GEL", "Lab B", ["Ibuprofeno"]),
    ("pv-flex", "ACTRON FLEX", "Lab B", ["Clorzoxazona", "Ibuprofeno"]),
    ("pv-lot", "LOTRIAL", "Lab C", ["Enalapril"]),
    ("pv-raro", "CREMA RARA", "Lab D", ["Rara"]),
]
SUSTANCIAS = [  # (nombre, interacciones)
    ("Ibuprofeno", "Puede reducir el efecto de los antihipertensivos."),
    ("Enalapril", "AINEs."),
    ("Hidroclorotiazida", "AINEs."),
    ("Clorzoxazona", ""),
    ("Rara", ""),
]
INTERACCIONES = [  # (origen, destino): se busca en las dos direcciones
    ("Ibuprofeno", "Enalapril"),
    ("Hidroclorotiazida", "Ibuprofeno"),
]
# Medicación de los pacientes (base de tratamiento).
CATALOGO = {
    "enalapril": ProductoResuelto("ENALAPRIL 10", ["Enalapril"]),
    "combo": ProductoResuelto("ENALAPRIL D", ["Enalapril", "Hidroclorotiazida"]),
    "sintrom": ProductoResuelto("SINTROM", ["Acenocumarol"]),
}


@pytest.fixture()
def grafo(tmp_path):
    ruta = tmp_path / "g.db"
    con = sqlite3.connect(ruta)
    con.executescript(
        "CREATE TABLE productos (producto_ref TEXT PRIMARY KEY, nombre_producto TEXT, laboratorio_nombre TEXT);"
        "CREATE TABLE producto_sustancia (producto_ref TEXT, sustancia_name TEXT);"
        "CREATE TABLE sustancias (nombre TEXT, interacciones TEXT);"
        "CREATE TABLE sustancia_interaccion (sustancia_origen TEXT, sustancia_destino TEXT, detalle TEXT);"
    )
    for ref, nombre, lab, principios in PRODUCTOS:
        con.execute("INSERT INTO productos VALUES (?, ?, ?)", (ref, nombre, lab))
        con.executemany("INSERT INTO producto_sustancia VALUES (?, ?)", [(ref, p) for p in principios])
    con.executemany("INSERT INTO sustancias VALUES (?, ?)", SUSTANCIAS)
    con.executemany("INSERT INTO sustancia_interaccion VALUES (?, ?, 'Párrafo de la monografía con 400 mg.')",
                    INTERACCIONES)
    con.commit()
    con.close()
    return ruta


def _indicar(s, medico, paciente, ref):
    data = MedicacionInput(paciente_id=paciente.id, producto_ref=ref, dosis_cantidad=1,
                           dosis_unidad="comprimido", tipo_pauta=TipoPauta.HORARIOS_FIJOS,
                           horarios_fijos=["08:00"], inicio=INICIO)
    return service.indicar_medicacion(s, medico, data, CATALOGO.__getitem__, ahora=INICIO)


@pytest.fixture()
def sesion(tmp_path):
    """Ana toma ENALAPRIL 10 y ENALAPRIL D (y tenía otro ENALAPRIL 10, suspendido); Beto, SINTROM."""
    with Session(init_db(get_engine(tmp_path / "t.db"))) as s:
        medico = pac.registrar_medico(s, "Dra. Pérez")
        ana = pac.registrar_paciente(s, medico, "Ana")
        beto = pac.registrar_paciente(s, medico, "Beto")
        _indicar(s, medico, ana, "enalapril")
        _indicar(s, medico, ana, "combo")
        suspendida = _indicar(s, medico, ana, "enalapril")
        service.suspender_medicacion(s, medico, suspendida.id, ahora=INICIO)
        _indicar(s, medico, beto, "sintrom")
        yield s, abrir_sesion_paciente(s, ana.id)


def _verificar(sesion, grafo, texto):
    s, ses = sesion
    return verificar_medicamento_externo(s, ses, texto, db_path=grafo)


def test_interaccion_documentada_con_su_medicacion_vigente(sesion, grafo):
    r = _verificar(sesion, grafo, "ibuprofeno")
    assert r["estado"] == "ok" and r["aviso"] == AVISO
    assert r["medicamento"] == {"nombre": "Ibuprofeno", "tipo": "sustancia", "principios_activos": ["Ibuprofeno"]}
    # Una por cada medicamento vigente (no la del suspendido) y en las dos direcciones de la tabla.
    assert sorted((i["con"], i["principio_existente"]) for i in r["interacciones"]) == [
        ("ENALAPRIL 10", "Enalapril"), ("ENALAPRIL D", "Enalapril"), ("ENALAPRIL D", "Hidroclorotiazida"),
    ]
    assert r["duplicidades"] == [] and r["sin_informacion"] == []


def test_no_devuelve_el_texto_de_la_monografia_ni_ids(sesion, grafo):
    texto = json.dumps(_verificar(sesion, grafo, "ibuprofeno"), ensure_ascii=False)
    assert "monografía" not in texto and "400 mg" not in texto and "med:" not in texto
    assert "SINTROM" not in texto  # D-19: solo la medicación del paciente de la sesión


def test_duplicidad_de_principio_activo(sesion, grafo):
    r = _verificar(sesion, grafo, "lotrial")
    assert r["estado"] == "ok" and r["medicamento"]["nombre"] == "LOTRIAL"
    assert sorted(d["con"] for d in r["duplicidades"]) == ["ENALAPRIL 10", "ENALAPRIL D"]


def test_sin_informacion_de_interacciones(sesion, grafo):
    r = _verificar(sesion, grafo, "crema rara")
    assert r["estado"] == "ok" and r["sin_informacion"] == ["Rara"] and r["interacciones"] == []


def test_ambiguo_verifica_igual_lo_que_tienen_en_comun(sesion, grafo):
    r = _verificar(sesion, grafo, "actron")
    assert r["estado"] == "ambiguo" and r["motivo"] == "varias_opciones"
    assert {o["nombre"] for o in r["opciones"]} == {"ACTRON GEL", "ACTRON FLEX"}
    comun = r["en_comun"]
    assert comun["principios_activos"] == ["Ibuprofeno"]
    assert {i["con"] for i in comun["interacciones"]} == {"ENALAPRIL 10", "ENALAPRIL D"}
    assert "Clorzoxazona" not in json.dumps(comun)  # solo trae ACTRON FLEX: no se verifica sin preguntar


def test_un_error_de_tipeo_nunca_se_verifica_sin_confirmar(sesion, grafo):
    r = _verificar(sesion, grafo, "ibuprofeni")
    assert r["estado"] == "ambiguo" and r["motivo"] == "posible_error_de_tipeo"
    assert r["opciones"][0]["nombre"] in {"Ibuprofeno", "IBUPROFENO 400"}
    assert "en_comun" not in r and "interacciones" not in r


def test_no_encontrado(sesion, grafo):
    r = _verificar(sesion, grafo, "zzzzqqq")
    assert r == {"estado": "no_encontrado", "consulta": "zzzzqqq", "aviso": AVISO}


@pytest.mark.parametrize("texto", ["", "   ", None, "quiero saber si " * 10])
def test_texto_invalido(sesion, grafo, texto):
    with pytest.raises(ConsultaInvalida):
        _verificar(sesion, grafo, texto)


def test_definicion_de_la_herramienta():
    assert HERRAMIENTA["name"] == "verificar_medicamento_externo"
    assert HERRAMIENTA["input_schema"]["required"] == ["texto"]
    assert list(HERRAMIENTA["input_schema"]["properties"]) == ["texto"]  # sin paciente_id (D-26)


# --- Base real -------------------------------------------------------------------------

real = pytest.mark.skipif(not GRAPH_DB_PATH.exists(), reason="falta Final/vademecum_graph.db")


@real
@pytest.mark.parametrize("texto", ["ibuprofeno", "actron"])
def test_base_real_ibuprofeno_con_sintrom(tmp_path, texto):
    """El caso del ejemplo E2 del prompt: ibuprofeno (o una marca) con un anticoagulante."""
    with Session(init_db(get_engine(tmp_path / "t.db"))) as s:
        medico = pac.registrar_medico(s, "Dra. Pérez")
        ana = pac.registrar_paciente(s, medico, "Ana")
        _indicar(s, medico, ana, "sintrom")
        r = verificar_medicamento_externo(s, abrir_sesion_paciente(s, ana.id), texto)
    chequeo = r if r["estado"] == "ok" else r["en_comun"]
    assert ("SINTROM", "Acenocumarol") in {(i["con"], i["principio_existente"]) for i in chequeo["interacciones"]}
