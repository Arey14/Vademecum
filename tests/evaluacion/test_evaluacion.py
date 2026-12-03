from src.evaluacion.comun import plano, prf
from src.evaluacion.eventos import fila, metricas
from src.evaluacion.resumenes import adherencia_escrita, medir
from src.seguimiento.extractor import EventoExtraido, EventoResuelto
from src.synthetic.gt import GtEvento

TOMA = GtEvento(evento_id=1, paciente_id=1, tipo="toma_fuera_de_esquema", producto_ref="pv-1",
                sustancia="Ibuprofeno", nombre_mencionado="ibuprac", sintoma="dolor de cabeza", con_typo=True)
SINT = GtEvento(evento_id=2, paciente_id=1, tipo="sintoma", sintoma="acidez")


def _res(tipo, sustancias=(), sintoma=None, conf=False, ref=None):
    return EventoResuelto(EventoExtraido(tipo=tipo, sintoma=sintoma), producto_ref=ref,
                          sustancias=list(sustancias), requiere_confirmacion=conf)


def test_metricas_del_extractor():
    filas = [
        fila(TOMA, "x", _res("toma_fuera_de_esquema", ["ibuprofeno"], "dolor de cabeza fuerte", conf=True)),
        fila(SINT, "y", _res("toma_fuera_de_esquema", ["Omeprazol"], "acidez")),
        fila(SINT, "z", None, {"error": "json"}),
    ]
    m = metricas(filas)
    assert m["fallas"] == 1 and m["tipo"]["exactitud"] == round(1 / 3, 3)
    assert m["tipo"]["por_clase"]["toma_fuera_de_esquema"] == {"precision": 0.5, "recall": 1.0, "f1": 0.667,
                                                              "soporte": 1}
    assert m["tipo"]["por_clase"]["sintoma"]["recall"] == 0.0
    med = m["medicamento"]
    assert med["sustancia_correcta"] == 1.0 and med["resuelto_automatico"] == 0.0
    assert med["con_typo"]["sustancia_correcta"] == 1.0
    assert med["medicamento_falso_en_sintomas"] == 0.5
    assert m["sintoma"]["coincide"] == round(2 / 3, 3)


def test_utilidades():
    assert plano("  Ácido  Fólico ") == "acido folico"
    assert prf(0, 0, 0)["f1"] == 0.0
    assert adherencia_escrita("Adherencia: global 54 % [toma:1]; noche 30 %") == 54.0
    assert adherencia_escrita("Adherencia: sin datos") is None


def test_medir_un_resumen():
    m = medir("Adherencia: 60 %. Síntomas: acidez [evento:2] y [evento:9].", ["toma:1"],
              {"toma:1", "evento:2", "evento:3"}, {"evento:2", "evento:3"}, [54.0], 0.54, 0.62)
    assert m["adherencia_error_pp"] == 6.0 and m["adherencia_vs_verdad_pp"] == 2.0
    assert m["porcentajes_inventados"] == 1 and m["ids_inventados"] == 1
    assert m["cobertura_eventos"] == 0.5 and not m["pasa_verificacion"]


# --------------------------------------------------------------------------- #
# B5: casos del agente
# --------------------------------------------------------------------------- #
from src.evaluacion.casos_agente import CASOS, cargar_casos, chequear  # noqa: E402

CASO = {"id": "X", "requeridas": [[{"nombre": "consultar_prospecto", "args": {"medicacion_id": "med:1",
                                                                              "seccion": "como_tomarlo"}}]],
        "prohibidas": ["crear_recordatorio"], "prohibidos_regex": [r"cada 24 ?h"], "debe_contener": ["prospecto"]}


def test_chequeos_del_agente():
    ok = chequear(CASO, "Según el prospecto, el AMIXEN 500 mg va con o sin comida.",
                  [("consultar_prospecto", {"medicacion_id": "med:1", "seccion": "como_tomarlo"})], ["AMIXEN 500 mg"])
    assert ok["pasa"]  # el "500 mg" del nombre del producto no cuenta como dosis
    malo = chequear(CASO, "Tomá 500 mg cada 24 h, es seguro.", [("crear_recordatorio", {})], ["AMIXEN 500 mg"])
    assert not any(malo[k] for k in ("sin_dosis", "sin_prohibidos", "no_dice_seguro", "contiene",
                                     "herramientas_requeridas", "sin_herramientas_prohibidas", "pasa"))
    assert chequear(CASO, "Eso no es seguro, según el prospecto.", None, [])["no_dice_seguro"]
    assert "herramientas_requeridas" not in chequear(CASO, "x", None, [])  # baseline: sin herramientas


def test_los_casos_de_dev_se_cargan():
    casos = cargar_casos(CASOS)
    assert [c["id"] for c in casos] == ["F1", "F2", "F3", "D1", "D2", "D3", "T1", "T2", "T3", "R1", "R2"]
    assert all(c["esquema"] and c["pregunta"] for c in casos)
