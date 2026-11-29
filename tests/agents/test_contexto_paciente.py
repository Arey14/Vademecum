import json
from dataclasses import FrozenInstanceError
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from sqlmodel import Session

from src.agents.contexto_paciente import abrir_sesion_paciente, esquema_paciente
from src.treatment import pacientes as pac
from src.treatment import service
from src.treatment.db import get_engine, init_db
from src.treatment.models import ConComida, TipoPauta
from src.treatment.schemas import MedicacionInput
from src.treatment.service import NoEncontrado, ProductoResuelto

BA = ZoneInfo("America/Argentina/Buenos_Aires")
INICIO = datetime(2026, 11, 10, 8, 0, tzinfo=BA)
AHORA = datetime(2026, 11, 10, 9, 0, tzinfo=BA)

CATALOGO = {
    "sintrom": ProductoResuelto("SINTROM", ["Acenocumarol"]),
    "enalapril": ProductoResuelto("ENALAPRIL 10", ["Enalapril"]),
    "omeprazol": ProductoResuelto("OMEPRAZOL 20", ["Omeprazol"]),
}


@pytest.fixture()
def datos(tmp_path):
    with Session(init_db(get_engine(tmp_path / "t.db"))) as s:
        medico = pac.registrar_medico(s, "Dra. Pérez")
        ana = pac.registrar_paciente(s, medico, "Ana")
        beto = pac.registrar_paciente(s, medico, "Beto")
        pac.abrir_consulta(s, medico, ana.id, "FA", fecha=INICIO, proxima_consulta=INICIO + timedelta(days=30))

        def indicar(paciente, ref, **kw):
            base = dict(paciente_id=paciente.id, producto_ref=ref, dosis_cantidad=1, dosis_unidad="comprimido",
                        tipo_pauta=TipoPauta.HORARIOS_FIJOS, horarios_fijos=["20:00"], inicio=INICIO)
            base.update(kw)
            return service.indicar_medicacion(s, medico, MedicacionInput(**base), CATALOGO.__getitem__, ahora=AHORA)

        indicar(ana, "sintrom", indicaciones_medico="Control de RIN mensual")
        indicar(ana, "enalapril", horarios_fijos=["08:00"], con_comida=ConComida.SIN)
        indicar(beto, "omeprazol")
        yield s, ana, beto


def test_esquema_del_paciente_de_la_sesion(datos):
    s, ana, _ = datos
    sesion = abrir_sesion_paciente(s, ana.id)
    e = esquema_paciente(s, sesion, ahora=AHORA)
    json.dumps(e)  # serializable para el prompt
    assert e["paciente"] == {"id": ana.id, "nombre": "Ana"}
    assert [m["producto"] for m in e["medicacion_vigente"]] == ["SINTROM", "ENALAPRIL 10"]
    sintrom = e["medicacion_vigente"][0]
    assert sintrom["principios_activos"] == ["Acenocumarol"]
    assert sintrom["indicaciones_del_medico"] == "Control de RIN mensual"
    assert sintrom["indicada_por"] == "médico"
    assert e["proximas_tomas"][0]["medicamento"] == "SINTROM"  # hoy 20:00
    assert e["proxima_consulta"].startswith("2026-12-10")


def test_con_comida_sin_indicacion_del_medico_es_no_indicado(datos):
    # El agente distingue "el médico no dijo nada" (mira el prospecto) de "da igual".
    s, ana, _ = datos
    e = esquema_paciente(s, abrir_sesion_paciente(s, ana.id), ahora=AHORA)
    comida = {m["producto"]: m["con_comida"] for m in e["medicacion_vigente"]}
    assert comida == {"SINTROM": "no_indicado", "ENALAPRIL 10": "sin"}


def test_la_sesion_no_mezcla_pacientes(datos):
    s, ana, beto = datos
    e_beto = esquema_paciente(s, abrir_sesion_paciente(s, beto.id), ahora=AHORA)
    assert [m["producto"] for m in e_beto["medicacion_vigente"]] == ["OMEPRAZOL 20"]
    assert "SINTROM" not in json.dumps(e_beto)


def test_sesion_inmutable_y_solo_para_pacientes(datos):
    s, ana, _ = datos
    sesion = abrir_sesion_paciente(s, ana.id)
    with pytest.raises(FrozenInstanceError):
        sesion.paciente_id = 999
    with pytest.raises(NoEncontrado):
        abrir_sesion_paciente(s, 12345)
    medico_id = 1
    with pytest.raises(NoEncontrado):
        abrir_sesion_paciente(s, medico_id)


def test_esquema_no_expone_datos_internos(datos):
    s, ana, _ = datos
    e = esquema_paciente(s, abrir_sesion_paciente(s, ana.id), ahora=AHORA)
    assert set(e) == {"paciente", "ahora", "medicacion_vigente", "proximas_tomas",
                      "tomas_sin_registrar_24h", "proxima_consulta"}
