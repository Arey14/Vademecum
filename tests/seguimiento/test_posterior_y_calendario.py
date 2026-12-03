import json
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from sqlmodel import Session, select

from src.llm.cliente import ClienteLLM, ClienteSimulado, Respuesta
from src.seguimiento.resumen import ResumenGenerado
from src.seguimiento.resumen_posterior import (
    datos_consulta,
    generar_resumen_posterior,
    problemas_del_resumen_posterior,
    ultimo_resumen_posterior,
)
from src.treatment import service
from src.treatment.calendario import ics_paciente
from src.treatment.db import get_engine, init_db
from src.treatment.models import (
    Consulta,
    EstadoToma,
    LlmRun,
    Medicacion,
    Rol,
    TipoPauta,
    TipoResumen,
    TomaProgramada,
    Usuario,
    Vinculo,
)
from src.treatment.permissions import PermisoDenegado
from src.treatment.schemas import MedicacionInput
from src.treatment.service import ProductoResuelto

BA = ZoneInfo("America/Argentina/Buenos_Aires")
T0 = datetime(2026, 11, 5, 8, 0, tzinfo=BA)       # primera consulta: Tafirol 08:00 y 20:00
AHORA = datetime(2026, 11, 10, 8, 30, tzinfo=BA)  # segunda consulta


def resolver(ref):
    return {"tafirol-1g": ProductoResuelto("TAFIROL 1g", ["Paracetamol"]),
            "ibupirac-400": ProductoResuelto("IBUPIRAC 400", ["Ibuprofeno"])}[ref]


def _entrada(pid, **kw):
    base = dict(paciente_id=pid, producto_ref="tafirol-1g", dosis_cantidad=1, dosis_unidad="comprimido",
                tipo_pauta=TipoPauta.HORARIOS_FIJOS, horarios_fijos=["08:00", "20:00"], inicio=T0,
                duracion_dias=10, zona_horaria="America/Argentina/Buenos_Aires")
    return MedicacionInput(**{**base, **kw})


@pytest.fixture()
def mundo(tmp_path):
    engine = init_db(get_engine(tmp_path / "t.db"))
    s = Session(engine)
    medico = Usuario(rol=Rol.MEDICO, nombre="Dra. Test")
    pac = Usuario(rol=Rol.PACIENTE, nombre="Pac Uno")
    otro = Usuario(rol=Rol.PACIENTE, nombre="Pac Dos")
    s.add_all([medico, pac, otro])
    s.commit()
    s.add(Vinculo(medico_id=medico.id, paciente_id=pac.id))
    c1 = Consulta(paciente_id=pac.id, medico_id=medico.id, fecha=T0)
    c2 = Consulta(paciente_id=pac.id, medico_id=medico.id, fecha=AHORA,
                  proxima_consulta=AHORA + timedelta(days=14))
    s.add_all([c1, c2])
    s.commit()
    taf = service.indicar_medicacion(s, medico, _entrada(pac.id, indicaciones_medico="Si hay fiebre, avisar"),
                                     resolver, consulta_id=c1.id, ahora=T0)
    # en la segunda consulta: cambia el horario del Tafirol y agrega Ibupirac
    taf2 = service.versionar_medicacion(s, medico, taf.id, {"horarios_fijos": ["09:00", "21:00"]},
                                        consulta_id=c2.id, ahora=AHORA)
    ibu = service.indicar_medicacion(s, medico, _entrada(pac.id, producto_ref="ibupirac-400", horarios_fijos=["13:00"],
                                                         inicio=AHORA, duracion_dias=5),
                                     resolver, consulta_id=c2.id, ahora=AHORA)
    yield dict(s=s, engine=engine, medico=medico, paciente=pac, otro=otro, c2=c2, taf2=taf2, ibu=ibu)
    s.close()


# --------------------------------------------------------------------------- #
# C4: resumen posterior para el paciente
# --------------------------------------------------------------------------- #
def test_datos_de_la_consulta(mundo):
    d = datos_consulta(mundo["s"], mundo["medico"], mundo["c2"], ahora=AHORA)
    assert [m["producto"] for m in d["cambios"]["agregadas"]] == ["IBUPIRAC 400"]
    assert d["cambios"]["modificadas"][0]["id"] == f"med:{mundo['taf2'].id}"
    assert d["proxima_consulta"] == "24/11/2026 08:30"
    json.dumps(d)


def test_verificacion_del_resumen_posterior():
    r = ResumenGenerado(resumen="Qué cambió: se agregó IBUPIRAC 400 a las 13:00 y otro de 600.",
                        hechos_citados=["med:2", "med:99"])
    p = problemas_del_resumen_posterior(r, {"med:2", "med:3"}, {"med:2", "med:3"}, {400.0, 13.0, 0.0})
    assert "med:3" in p[0] and "med:99" in p[1] and "600" in p[2]
    con_ids = ResumenGenerado(resumen="Qué cambió: se agregó IBUPIRAC [med:2].", hechos_citados=["med:2"])
    assert any("corchetes" in x for x in problemas_del_resumen_posterior(con_ids, {"med:2"}, {"med:2"}, {400.0}))


def test_genera_reintenta_y_lo_ve_el_paciente(mundo):
    s, taf2, ibu = mundo["s"], mundo["taf2"], mundo["ibu"]
    malo = json.dumps({"resumen": "Qué cambió: el TAFIROL 1g pasa a las 09:00 y 21:00, y sumá 600 de algo. "
                                  "Cómo queda tu medicación: igual. Próxima consulta: pronto.",
                       "hechos_citados": [f"med:{taf2.id}"]})
    bueno = json.dumps({"resumen": "Qué cambió: el TAFIROL 1g pasa a las 09:00 y 21:00, y tu médico sumó "
                                   "IBUPIRAC 400, 1 comprimido a las 13:00. Cómo queda tu medicación: esos dos. "
                                   "Próxima consulta: 24/11/2026 a las 08:30.",
                        "hechos_citados": [f"med:{taf2.id}", f"med:{ibu.id}"]})
    cliente = ClienteLLM(ClienteSimulado([Respuesta(texto=malo), Respuesta(texto=bueno)]), engine=mundo["engine"])
    resumen, _ = generar_resumen_posterior(s, cliente, mundo["medico"], mundo["c2"].id, ahora=AHORA)
    assert resumen.tipo == TipoResumen.POST_PACIENTE and resumen.contenido.startswith("Qué cambió")
    assert s.get(LlmRun, resumen.llm_run_id).tarea == "resumen_posterior"
    error = cliente.principal.pedidos[1]["mensajes"][-1]["content"]
    assert f"med:{ibu.id}" in error and "600" in error  # se le dijo qué faltaba y qué inventó
    assert ultimo_resumen_posterior(s, mundo["paciente"], mundo["paciente"].id).id == resumen.id
    with pytest.raises(PermisoDenegado):
        ultimo_resumen_posterior(s, mundo["otro"], mundo["paciente"].id)


# --------------------------------------------------------------------------- #
# C5: exportación .ics
# --------------------------------------------------------------------------- #
def test_ics_con_tomas_pendientes_y_consulta(mundo):
    s, pac = mundo["s"], mundo["paciente"]
    primera = s.exec(select(TomaProgramada).where(TomaProgramada.fecha_hora_prevista >= AHORA)
                     .order_by(TomaProgramada.fecha_hora_prevista)).first()
    service.registrar_toma(s, pac, primera.id, EstadoToma.TOMADA, cuando=primera.fecha_hora_prevista,
                           ahora=primera.fecha_hora_prevista)
    ics = ics_paciente(s, pac, pac.id, dias=1, ahora=AHORA)

    assert ics.startswith("BEGIN:VCALENDAR\r\n") and ics.endswith("END:VCALENDAR\r\n")
    assert all(len(linea.encode("utf-8")) <= 75 for linea in ics.split("\r\n"))
    desplegado = ics.replace("\r\n ", "")
    pendientes = s.exec(select(TomaProgramada).where(
        TomaProgramada.estado == EstadoToma.PENDIENTE, TomaProgramada.fecha_hora_prevista >= AHORA,
        TomaProgramada.fecha_hora_prevista < AHORA + timedelta(days=1))).all()
    assert desplegado.count("BEGIN:VEVENT") == len(pendientes) + 1  # + la consulta
    assert f"UID:toma-{primera.id}@medicamentia" not in desplegado     # la ya tomada no va
    assert "SUMMARY:Tomar IBUPIRAC 400 (1 comprimido)" in desplegado
    assert "Si hay fiebre\\, avisar" in desplegado                     # comas escapadas
    assert "SUMMARY:Consulta médica" in desplegado and "TRIGGER:-P1D" in desplegado
    assert "DTSTART:20261124T113000Z" in desplegado                    # 08:30 de Buenos Aires en UTC


def test_ics_respeta_permisos(mundo):
    with pytest.raises(PermisoDenegado):
        ics_paciente(mundo["s"], mundo["otro"], mundo["paciente"].id, ahora=AHORA)
    # el médico vinculado también puede generarlo
    assert "BEGIN:VEVENT" in ics_paciente(mundo["s"], mundo["medico"], mundo["paciente"].id, ahora=AHORA)
