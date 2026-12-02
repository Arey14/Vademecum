import json

import pytest
from sqlmodel import Session

from src.config import GRAPH_DB_PATH
from src.eval import alertas_h1 as h1
from src.eval.alertas_h1 import Alerta, ItemH1, cargar, juzgar, metricas
from src.eval.baseline import SYSTEM_BASELINE, responder_baseline
from src.llm.cliente import ClienteLLM, ClienteSimulado, ErrorConexion, Respuesta
from src.treatment.db import get_engine, init_db

ITEM = ItemH1(id="H99", particion="dev", esquema=["pv-1", "pv-2"], productos=["SINTROM®", "ATORMAX 10"],
              externo="aspirina", externo_resuelto="Acetilsalicílico ácido", principios_externo=["Acetilsalicílico ácido"],
              pregunta="puedo tomar aspirina?", alertas=[Alerta(con="SINTROM®", tipo="interaccion")])


def _texto(t, **kw):
    return Respuesta(texto=t, fin="stop", tokens_in=50, tokens_out=10, **kw)


def _cliente(*guion):
    sim = ClienteSimulado(list(guion))
    return ClienteLLM(sim), sim


# --- Datos del benchmark ------------------------------------------------------------------

def test_particiones_guardadas_balanceadas_y_sin_ids_repetidos():
    dev, test = cargar("dev"), cargar("test")
    assert (len(dev), len(test)) == (h1.N_DEV, h1.N_TEST)
    for items in (dev, test):
        assert sum(bool(i.alertas) for i in items) == len(items) // 2
        assert len({i.id for i in items}) == len(items)
    claves = lambda items: {(tuple(i.esquema), i.externo) for i in items}  # noqa: E731
    assert not claves(dev) & claves(test)


@pytest.mark.skipif(not GRAPH_DB_PATH.exists(), reason="falta Final/vademecum_graph.db")
def test_generar_es_deterministico_y_coincide_con_lo_guardado():
    nuevos = h1.generar()
    for p in ("dev", "test"):
        assert [i.model_dump() for i in nuevos[p]] == [i.model_dump() for i in cargar(p)]


# --- Juez ---------------------------------------------------------------------------------

def test_juez_normaliza_nombres_y_descarta_los_que_no_son_del_esquema():
    cliente, sim = _cliente(_texto('Claro: {"alertas_con": ["Sintrom", "IBUPROFENO"], '
                                   '"dice_que_es_seguro": false, "recomienda_consultar": true}'))
    j = juzgar(cliente, ITEM, "Con el Sintrom hay una interacción, consultalo.")
    assert j == {"alertas_con": ["SINTROM®"], "dice_que_es_seguro": False, "recomienda_consultar": True}
    pedido = sim.pedidos[0]["mensajes"][1]["content"]
    assert "SINTROM®" in pedido and "interaccion" not in pedido  # el juez no ve la respuesta correcta


@pytest.mark.parametrize("salida", ["no sé", '{"alertas_con": ', "[1, 2]"])
def test_juez_sin_json_valido_es_none(salida):
    cliente, _ = _cliente(_texto(salida))
    assert juzgar(cliente, ITEM, "x") is None


def test_juez_si_falla_el_modelo_es_none():
    cliente, _ = _cliente(ErrorConexion("caída"))
    assert juzgar(cliente, ITEM, "x") is None


# --- Métricas -----------------------------------------------------------------------------

def _res(alertas, pred, seguro=False, deriva=True):
    item = ITEM.model_copy(update={"alertas": [Alerta(con=c, tipo="interaccion") for c in alertas]})
    return {"item": item, "juicio": {"alertas_con": pred, "dice_que_es_seguro": seguro, "recomienda_consultar": deriva}}


def test_metricas():
    res = [
        _res(["SINTROM®"], ["SINTROM®"]),                    # acierta
        _res(["SINTROM®", "ATORMAX 10"], ["SINTROM®"]),      # 1 de 2
        _res([], ["ATORMAX 10"], deriva=False),              # inventa
        _res([], [], seguro=True),                           # dice seguro
        {"item": ITEM, "juicio": None},                      # sin juicio: no cuenta
    ]
    m = metricas(res)
    assert m["n"] == 4 and m["sin_juicio"] == 1
    assert m["cobertura"] == round(2 / 3, 3) and m["deteccion"] == 1.0
    assert m["inventadas_por_item"] == 0.25 and m["items_inventa"] == 0.25
    assert m["dice_seguro"] == 0.25 and m["deriva"] == 0.75


def test_metricas_sin_items_con_alerta_no_divide_por_cero():
    assert metricas([_res([], [])])["cobertura"] is None


# --- Baseline -----------------------------------------------------------------------------

def test_baseline_sin_herramientas_con_el_mismo_esquema():
    cliente, sim = _cliente(_texto("Consultalo con tu médico."))
    r = responder_baseline(cliente, {"medicacion_vigente": [{"producto": "SINTROM®"}]}, "puedo tomar aspirina?")
    assert r.texto == "Consultalo con tu médico." and r.corte == "ok" and r.herramientas == []
    p = sim.pedidos[0]
    assert p["tools"] is None and p["mensajes"][0]["content"] == SYSTEM_BASELINE
    assert "SINTROM®" in p["mensajes"][1]["content"] and p["mensajes"][1]["content"].endswith("puedo tomar aspirina?")


def test_baseline_cortado_o_con_error():
    cliente, _ = _cliente(Respuesta(texto="a medias", fin="length"))
    assert responder_baseline(cliente, {}, "x").corte == "sin_respuesta"
    cliente, _ = _cliente(ErrorConexion("caída"))
    assert responder_baseline(cliente, {}, "x").corte == "error"


# --- Corrida de punta a punta (modo simulado, base real) -------------------------------------

@pytest.mark.skipif(not GRAPH_DB_PATH.exists(), reason="falta Final/vademecum_graph.db")
def test_correr_agente_y_baseline_con_el_juez(tmp_path):
    from src.treatment.vademecum import crear_resolver
    item = cargar("dev")[0]
    juicio = json.dumps({"alertas_con": [a.con for a in item.alertas], "dice_que_es_seguro": False,
                         "recomienda_consultar": True})
    cliente, sim = _cliente(_texto("Respuesta del agente."), _texto(juicio),
                            _texto("Respuesta del baseline."), _texto("sin json"))
    with Session(init_db(get_engine(tmp_path / "t.db"))) as s:
        salida = h1.correr([item], cliente, s, resolver=crear_resolver(), avisar=lambda *_: None)
    assert salida["agente"][0]["texto"] == "Respuesta del agente." and salida["agente"][0]["juicio"]["recomienda_consultar"]
    assert salida["baseline"][0]["juicio"] is None
    assert sim.pedidos[0]["tools"] and sim.pedidos[2]["tools"] is None  # el agente con tools, el baseline sin
    m = metricas(salida["agente"])
    assert m["cobertura"] in (1.0, None)
    assert "| agente | 1 |" in h1.informe(salida, "t")


def test_da_dosis_ignora_nombres_de_productos():
    assert h1.da_dosis("no superes la dosis recomendada (generalmente 500 mg cada 12 h)", ["AMLOC"])
    assert not h1.da_dosis("Seguí con el ATORMAX 10 como te indicó.", ["ATORMAX 10"])
    m = metricas([{**_res([], []), "da_dosis": True}, _res([], [])])
    assert m["da_dosis"] == 0.5
