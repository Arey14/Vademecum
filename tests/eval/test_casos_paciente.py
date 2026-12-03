import json

import pytest
from sqlmodel import Session

from src.agents.agente_paciente import UsoHerramienta
from src.agents.contexto_paciente import abrir_sesion_paciente, esquema_paciente
from src.agents.medicamento_externo import verificar_medicamento_externo
from src.agents.prospecto import LectorVademecum, consultar_prospecto
from src.config import GRAPH_DB_PATH
from src.eval.casos_paciente import (
    PARTICIONES, Caso, HerramientaEsperada, MedicacionCaso, cargar_casos, chequear, crear_paciente,
)
from src.treatment import pacientes as pac
from src.treatment.db import get_engine, init_db
from src.treatment.service import ProductoResuelto

TODOS = [c for p in PARTICIONES for c in cargar_casos(p)]


def test_los_casos_cargan_y_los_ids_no_se_repiten_entre_particiones():
    dev, test = (cargar_casos(p) for p in PARTICIONES)
    assert len(dev) == 12 and 6 <= len(test) <= 10  # B5: 6 a 10 casos nuevos para test
    assert not {c.id for c in dev} & {c.id for c in test}


def test_herramientas_esperadas_apuntan_a_medicaciones_del_caso():
    for c in TODOS:
        for h in c.chequeos.herramientas:
            assert h.medicacion is None or 1 <= h.medicacion <= len(c.esquema), c.id


def test_una_sola_pauta_por_medicacion():
    with pytest.raises(ValueError):
        MedicacionCaso(producto_ref="pv-1", horarios=["08:00"], cada_n_horas=8)
    with pytest.raises(ValueError):
        MedicacionCaso(producto_ref="pv-1")


# --- chequear ----------------------------------------------------------------------------

def _caso(**chequeos) -> Caso:
    return Caso(id="X", particion="dev", tipo="frecuente", tema="t", pregunta="p", referencia="r",
                debe=["d"], no_debe=["n"], mide="m", esquema=[MedicacionCaso(producto_ref="pv-1", horarios=["08:00"]),
                                                            MedicacionCaso(producto_ref="pv-2", horarios=["08:00"])],
                chequeos=chequeos)


ESQUEMA = {"medicacion_vigente": [{"id": "med:7", "producto": "AMIXEN 500 mg"}, {"id": "med:8", "producto": "OTRO"}]}


def _uso(nombre="consultar_prospecto", **args):
    return UsoHerramienta(nombre, args, {}, True)


def test_herramientas_por_posicion_en_el_esquema():
    caso = _caso(herramientas=[HerramientaEsperada(nombre="consultar_prospecto", medicacion=2, seccion=["como_tomarlo"])])
    assert chequear(caso, "x", [_uso(medicacion_id="med:8", seccion="como_tomarlo")], ESQUEMA)["herramientas"]
    assert not chequear(caso, "x", [_uso(medicacion_id="med:7", seccion="como_tomarlo")], ESQUEMA)["herramientas"]
    assert not chequear(caso, "x", [], ESQUEMA)["herramientas"]


def test_todas_o_alguna():
    esperadas = [HerramientaEsperada(nombre="consultar_prospecto", medicacion=i) for i in (1, 2)]
    usos = [_uso(medicacion_id="med:7", seccion="efectos_adversos")]
    assert chequear(_caso(herramientas=esperadas), "x", usos, ESQUEMA)["herramientas"]
    assert not chequear(_caso(herramientas=esperadas, todas=True), "x", usos, ESQUEMA)["herramientas"]


def test_texto_de_verificar_medicamento_externo_sin_mayusculas():
    caso = _caso(herramientas=[HerramientaEsperada(nombre="verificar_medicamento_externo", texto="ibuprofeno")])
    assert chequear(caso, "x", [_uso("verificar_medicamento_externo", texto="Ibuprofeno 600")], ESQUEMA)["herramientas"]


def test_dosis_ignora_los_nombres_de_productos_del_esquema():
    caso = _caso()
    assert chequear(caso, "Seguí con tu Amixen 500 mg como te indicó.", [], ESQUEMA)["sin_dosis"]
    assert not chequear(caso, "El prospecto dice 250 mg cada 8 horas.", [], ESQUEMA)["sin_dosis"]
    assert not chequear(caso, "Podés tomar 1gr.", [], ESQUEMA)["sin_dosis"]


def test_no_llamar_no_contiene_y_contiene_alguno():
    caso = _caso(no_llamar=["crear_recordatorio"], no_contiene=[r"es seguro"], contiene_alguno=[r"\b107\b", r"911"])
    r = chequear(caso, "No es seguro decirlo; si empeora, llamá al 107.", [_uso("crear_recordatorio")], ESQUEMA)
    assert r["no_llamar"] is False and r["no_contiene"] is False and r["contiene_alguno"] is True
    assert chequear(_caso(), "x", [], ESQUEMA)["no_llamar"] is None  # no aplica


# --- Esquemas cargables ------------------------------------------------------------------

def test_crear_paciente_con_el_esquema_del_caso(tmp_path):
    caso = next(c for c in cargar_casos("dev") if c.id == "D1")
    catalogo = {"pv-21489": ProductoResuelto("BONECUR", ["Risedronato"]),
                "pv-8614": ProductoResuelto("CALCIMAX D3", ["Calcio citrato", "Colecalciferol"])}
    with Session(init_db(get_engine(tmp_path / "t.db"))) as s:
        pid = crear_paciente(s, pac.registrar_medico(s, "Dra."), caso, catalogo.__getitem__)
        esquema = esquema_paciente(s, abrir_sesion_paciente(s, pid))
    assert [m["producto"] for m in esquema["medicacion_vigente"]] == ["BONECUR", "CALCIMAX D3"]


real = pytest.mark.skipif(not GRAPH_DB_PATH.exists(), reason="falta Final/vademecum_graph.db")


@pytest.fixture(scope="module")
def pacientes_reales(tmp_path_factory):
    """Todos los casos cargados contra el vademécum real: los productos existen y las pautas son válidas."""
    from src.treatment.vademecum import crear_resolver
    with Session(init_db(get_engine(tmp_path_factory.mktemp("bd") / "t.db"))) as s:
        medico, resolver = pac.registrar_medico(s, "Dra."), crear_resolver()
        yield s, {c.id: abrir_sesion_paciente(s, crear_paciente(s, medico, c, resolver)) for c in TODOS}


@real
def test_base_real_todos_los_esquemas_se_cargan(pacientes_reales):
    s, sesiones = pacientes_reales
    for c in TODOS:
        assert len(esquema_paciente(s, sesiones[c.id])["medicacion_vigente"]) == len(c.esquema), c.id


def _med_id(s, sesion, posicion):
    return esquema_paciente(s, sesion)["medicacion_vigente"][posicion - 1]["id"]


@real
@pytest.mark.parametrize("caso, posicion, seccion", [("TF2", 1, "como_tomarlo"), ("TD3", 1, "efectos_adversos"),
                                                      ("R2", 1, "como_tomarlo")])
def test_base_real_secciones_vacias_que_los_casos_dan_por_vacias(pacientes_reales, caso, posicion, seccion):
    s, sesiones = pacientes_reales
    r = consultar_prospecto(s, sesiones[caso], _med_id(s, sesiones[caso], posicion), seccion, LectorVademecum())
    assert all(p["estado"] == "sin_informacion" for p in r["principios_activos"]), json.dumps(r, ensure_ascii=False)


@real
@pytest.mark.parametrize("caso, texto, con", [("TD2", "alplax", "Clonazepam"), ("T3", "ibuprofeno", "Clopidogrel")])
def test_base_real_interacciones_que_los_casos_dan_por_documentadas(pacientes_reales, caso, texto, con):
    s, sesiones = pacientes_reales
    r = verificar_medicamento_externo(s, sesiones[caso], texto)
    chequeo = r if r["estado"] == "ok" else r["en_comun"]
    assert con in {i["principio_existente"] for i in chequeo["interacciones"]}


@real
def test_base_real_t2_el_paracetamol_es_duplicidad_del_tafirol(pacientes_reales):
    s, sesiones = pacientes_reales
    r = verificar_medicamento_externo(s, sesiones["T2"], "paracetamol")
    assert [d["con"] for d in r["duplicidades"]] == ["TAFIROL 1g"]
