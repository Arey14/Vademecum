import json
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from sqlmodel import Session, select
from streamlit.testing.v1 import AppTest

from src.config import GRAPH_DB_PATH
from src.llm.cliente import ClienteLLM, ClienteSimulado, LlamadaTool, Respuesta
from src.seguimiento.extractor import registrar_evento_paciente
from src.seguimiento.resumen import ultimo_resumen_previo
from src.treatment import pacientes as pac
from src.treatment import service
from src.treatment.db import get_engine, init_db
from src.treatment.esquema import eventos_recientes, marcar_alerta_vista, tomas_agenda
from src.treatment.models import (
    Alerta,
    EstadoToma,
    EventoPaciente,
    Resumen,
    Severidad,
    TipoAlerta,
    TipoEvento,
    TipoPauta,
    TipoResumen,
    TomaProgramada,
    utcnow,
)
from src.treatment.permissions import PermisoDenegado
from src.treatment.schemas import MedicacionInput
from src.treatment.service import ProductoResuelto, ServicioError

BA = ZoneInfo("America/Argentina/Buenos_Aires")
requiere_grafo = pytest.mark.skipif(not GRAPH_DB_PATH.exists(), reason="no está la base del grafo")


def _resolver(ref):
    return {
        "pv-3989": ProductoResuelto("SINTROM", ["Acenocumarol"]),
        "pv-1": ProductoResuelto("TAFIROL 1g", ["Paracetamol"]),
    }[ref]


@pytest.fixture()
def entorno(tmp_path):
    engine = init_db(get_engine(tmp_path / "ui_test.db"))
    ahora = utcnow().replace(minute=0, second=0, microsecond=0)
    with Session(engine) as s:
        medico = pac.registrar_medico(s, "Dra. UI")
        otro_medico = pac.registrar_medico(s, "Dr. Ajeno")
        paciente = pac.registrar_paciente(s, medico, "Ana Prueba")
        consulta = pac.abrir_consulta(
            s, medico, paciente.id, diagnostico="Anticoagulación",
            proxima_consulta=ahora + timedelta(days=15),
            fecha=ahora - timedelta(days=3),
        )
        # Medicación iniciada hace 3 días para tener tomas vencidas + próximas en ventana de agenda
        data = MedicacionInput(
            paciente_id=paciente.id,
            producto_ref="pv-3989",
            dosis_cantidad=1,
            dosis_unidad="comprimido",
            tipo_pauta=TipoPauta.CADA_N_HORAS,
            cada_n_horas=12,
            inicio=ahora - timedelta(days=2),
            duracion_dias=10,
        )
        med = service.indicar_medicacion(
            s, medico, data, _resolver, consulta_id=consulta.id, ahora=ahora - timedelta(days=2)
        )
        alerta = Alerta(
            paciente_id=paciente.id,
            medicacion_id=med.id,
            tipo=TipoAlerta.INTERACCION,
            severidad=Severidad.AMARILLO,
            entre=["Acenocumarol", "Ibuprofeno"],
            explicacion="Interacción de prueba.",
        )
        s.add(alerta)
        s.commit()
        s.refresh(alerta)
        ids = {
            "engine": engine,
            "db_path": tmp_path / "ui_test.db",
            "medico_id": medico.id,
            "otro_medico_id": otro_medico.id,
            "paciente_id": paciente.id,
            "consulta_id": consulta.id,
            "med_id": med.id,
            "alerta_id": alerta.id,
            "ahora": ahora,
        }
    return ids


# --------------------------------------------------------------------------- #
# Helpers de servicio / dominio (C1, C2, D2)
# --------------------------------------------------------------------------- #
def test_tomas_agenda_y_permisos(entorno):
    with Session(entorno["engine"]) as s:
        pac_u = pac.identificar_paciente(s, entorno["paciente_id"])
        med_u = s.get(type(pac_u), entorno["medico_id"])
        ajeno = s.get(type(pac_u), entorno["otro_medico_id"])
        tomas = tomas_agenda(s, pac_u, pac_u.id, ahora=entorno["ahora"], horas_atras=24, dias_adelante=2)
        assert len(tomas) >= 3
        assert all(t["producto"] == "SINTROM" for t in tomas)
        assert tomas_agenda(s, med_u, pac_u.id, ahora=entorno["ahora"])
        with pytest.raises(PermisoDenegado):
            tomas_agenda(s, ajeno, pac_u.id, ahora=entorno["ahora"])


def test_marcar_alerta_vista_y_permisos(entorno):
    with Session(entorno["engine"]) as s:
        pac_u = pac.identificar_paciente(s, entorno["paciente_id"])
        med_u = s.get(type(pac_u), entorno["medico_id"])
        ajeno = s.get(type(pac_u), entorno["otro_medico_id"])
        with pytest.raises(PermisoDenegado):
            marcar_alerta_vista(s, pac_u, entorno["alerta_id"])
        with pytest.raises(PermisoDenegado):
            marcar_alerta_vista(s, ajeno, entorno["alerta_id"])
        a = marcar_alerta_vista(s, med_u, entorno["alerta_id"], ahora=entorno["ahora"])
        assert a.visto_por_medico is True and a.fecha_visto == entorno["ahora"]


@requiere_grafo
def test_registrar_evento_paciente_crea_alerta_en_interaccion(entorno):
    payload = json.dumps({
        "tipo": "toma_fuera_de_esquema",
        "medicamento_mencionado": "ibupirac",
        "medicamento_normalizado": "ibuprofeno",
        "sintoma": "dolor de cabeza",
    })
    cliente = ClienteLLM(ClienteSimulado([Respuesta(texto=payload)]), engine=entorno["engine"])
    with Session(entorno["engine"]) as s:
        pac_u = pac.identificar_paciente(s, entorno["paciente_id"])
        res = registrar_evento_paciente(s, pac_u, "me tome un ibupirac por dolor de cabeza", cliente)
        assert res["error_llm"] is None
        assert res["evento"].tipo == TipoEvento.TOMA_FUERA_DE_ESQUEMA
        assert res["chequeo"] is not None
        assert len(res["chequeo"]["interacciones"]) >= 1
        assert len(res["alertas"]) >= 1
        assert res["alertas"][0].evento_id == res["evento"].id
        assert eventos_recientes(s, pac_u, pac_u.id)[0].id == res["evento"].id


def test_registrar_evento_conserva_mensaje_si_llm_falla(entorno):
    # ClienteSimulado sin guion devuelve texto plano -> SalidaInvalida; el evento igual se guarda.
    cliente = ClienteLLM(ClienteSimulado(), engine=entorno["engine"])
    with Session(entorno["engine"]) as s:
        pac_u = pac.identificar_paciente(s, entorno["paciente_id"])
        res = registrar_evento_paciente(s, pac_u, "me duele la panza", cliente)
        assert res["error_llm"] is not None
        assert res["evento"].id is not None
        assert s.get(EventoPaciente, res["evento"].id).texto_original == "me duele la panza"
        with pytest.raises(ServicioError):
            registrar_evento_paciente(s, pac_u, "   ", cliente)


@requiere_grafo
def test_registrar_evento_ambiguo_no_crea_alerta(entorno):
    payload = json.dumps({
        "tipo": "toma_fuera_de_esquema",
        "medicamento_mencionado": "ibu",
        "medicamento_normalizado": None,
        "sintoma": "dolor",
    })
    cliente = ClienteLLM(ClienteSimulado([Respuesta(texto=payload)]), engine=entorno["engine"])
    with Session(entorno["engine"]) as s:
        pac_u = pac.identificar_paciente(s, entorno["paciente_id"])
        res = registrar_evento_paciente(s, pac_u, "me tome un ibu", cliente)
        assert res["resuelto"] is not None
        assert res["resuelto"].requiere_confirmacion is True
        assert res["chequeo"] is None
        assert res["alertas"] == []


# --------------------------------------------------------------------------- #
# Streamlit AppTest: C1 (agenda), B6 (chat), D2 (eventos), C2 (panel médico)
# --------------------------------------------------------------------------- #
def _run_paciente_app(monkeypatch, engine, cliente_factory):
    import src.ui.esquema_views as ev
    monkeypatch.setattr(ev, "_engine", lambda: engine)
    monkeypatch.setattr(ev, "_cliente_llm", cliente_factory)

    def _app():
        from src.ui.esquema_views import render_paciente_view
        render_paciente_view()

    return AppTest.from_function(_app, default_timeout=15)


def _run_medico_app(monkeypatch, engine, cliente_factory):
    import src.ui.esquema_views as ev
    monkeypatch.setattr(ev, "_engine", lambda: engine)
    monkeypatch.setattr(ev, "_cliente_llm", cliente_factory)

    def _app():
        from src.ui.esquema_views import render_medico_view
        render_medico_view()

    return AppTest.from_function(_app, default_timeout=15)


@requiere_grafo
def test_ui_paciente_agenda_chat_y_eventos(monkeypatch, entorno):
    # Guion: 1) turno de chat con tool call + respuesta; 2) extracción de evento D2.
    guion = [
        Respuesta(
            texto="",
            tool_calls=[LlamadaTool(
                id="call_1",
                nombre="consultar_prospecto",
                argumentos={"medicacion_id": f"med:{entorno['med_id']}", "seccion": "para_que_sirve"},
            )],
            fin="tool_calls",
        ),
        Respuesta(texto="El SINTROM es un anticoagulante oral.", fin="stop"),
        Respuesta(
            texto=json.dumps({
                "tipo": "toma_fuera_de_esquema",
                "medicamento_mencionado": "ibupirac",
                "medicamento_normalizado": "ibuprofeno",
                "sintoma": "dolor de cabeza",
            }),
            fin="stop",
        ),
    ]
    sim = ClienteSimulado(guion)
    cliente = ClienteLLM(sim, engine=entorno["engine"])

    at = _run_paciente_app(monkeypatch, entorno["engine"], lambda: cliente)
    at.run()
    assert not at.exception

    # Ingresar con el ID del paciente
    at.number_input[0].set_value(entorno["paciente_id"]).run()
    at.button[0].click().run()
    assert not at.exception

    # C1: tildar primera toma como tomada y segunda como omitida
    toma_ok_btns = [b for b in at.button if (b.key or "").startswith("toma_ok_")]
    assert toma_ok_btns, "La agenda debería mostrar botones para tildar tomas"
    primera_id = int(toma_ok_btns[0].key.split("_")[-1])
    toma_ok_btns[0].click().run()
    assert not at.exception
    with Session(entorno["engine"]) as s:
        assert s.get(TomaProgramada, primera_id).estado == EstadoToma.TOMADA

    toma_om_btns = [b for b in at.button if (b.key or "").startswith("toma_om_") and not b.disabled]
    assert len(toma_om_btns) >= 2
    segunda_id = int(toma_om_btns[1].key.split("_")[-1])
    toma_om_btns[1].click().run()
    assert not at.exception
    with Session(entorno["engine"]) as s:
        assert s.get(TomaProgramada, segunda_id).estado == EstadoToma.OMITIDA

    # B6: enviar pregunta en el chat y verificar que ejecutó la tool y mostró respuesta
    assert len(at.chat_input) == 1
    at.chat_input[0].set_value("para que sirve el sintrom?").run()
    assert not at.exception
    assert any("anticoagulante oral" in m.value for m in at.markdown)
    assert len(sim.pedidos) == 2  # 1 tool call + 1 respuesta final

    # Reset de conversación del chat
    btn_reset = [b for b in at.button if b.key == f"chat_reset_{entorno['paciente_id']}"][0]
    btn_reset.click().run()
    assert not at.exception
    assert not any("anticoagulante oral" in m.value for m in at.markdown)

    # D2: reportar evento en texto libre (dentro de st.form: set_value + click sin rerun intermedio)
    at.text_area[0].set_value("me tome un ibupirac ayer porque me dolia la cabeza")
    btn_evento = [b for b in at.button if "Registrar y analizar" in b.label][0]
    btn_evento.click().run()
    assert not at.exception
    with Session(entorno["engine"]) as s:
        evs = s.exec(select(EventoPaciente).where(EventoPaciente.paciente_id == entorno["paciente_id"])).all()
        assert len(evs) == 1 and evs[0].tipo == TipoEvento.TOMA_FUERA_DE_ESQUEMA
        alertas_ev = s.exec(select(Alerta).where(Alerta.evento_id == evs[0].id)).all()
        assert len(alertas_ev) >= 1


def test_ui_medico_seguimiento_y_resumenes(monkeypatch, entorno):
    with Session(entorno["engine"]) as s:
        pac_u = pac.identificar_paciente(s, entorno["paciente_id"])
        toma = s.exec(select(TomaProgramada).order_by(TomaProgramada.fecha_hora_prevista)).first()
        service.registrar_toma(s, pac_u, toma.id, EstadoToma.TOMADA, cuando=toma.fecha_hora_prevista,
                               ahora=toma.fecha_hora_prevista)

    # Guion: 1) resumen previo (sin porcentajes inventados ni ids inventados), 2) resumen posterior
    res_previo = json.dumps({
        "resumen": (
            f"Adherencia: registrada en período. Patrones: sin datos. "
            f"Automedicación y síntomas: sin datos. Cambios de medicación: SINTROM [med:{entorno['med_id']}]. "
            f"Alertas: interacción [alerta:{entorno['alerta_id']}]. Para revisar en la consulta: adherencia."
        ),
        "hechos_citados": [f"med:{entorno['med_id']}", f"alerta:{entorno['alerta_id']}"],
    })
    res_post = json.dumps({
        "resumen": (
            "Qué cambió: tu médico indicó SINTROM.\n"
            "Cómo queda tu medicación: SINTROM 1 comprimido cada 12 horas.\n"
            "Próxima consulta: agendada."
        ),
        "hechos_citados": [f"med:{entorno['med_id']}"],
    })
    cliente = ClienteLLM(ClienteSimulado([Respuesta(texto=res_previo), Respuesta(texto=res_post)]),
                         engine=entorno["engine"])

    at = _run_medico_app(monkeypatch, entorno["engine"], lambda: cliente)
    at.run()
    assert not at.exception

    # C2: marcar alerta vista desde la pestaña de seguimiento
    btn_vista = [b for b in at.button if b.key == f"alerta_vista_{entorno['alerta_id']}"]
    assert len(btn_vista) == 1
    btn_vista[0].click().run()
    assert not at.exception
    with Session(entorno["engine"]) as s:
        assert s.get(Alerta, entorno["alerta_id"]).visto_por_medico is True

    # C2: generar resumen previo
    btn_prev = [b for b in at.button if b.key == f"btn_resumen_previo_{entorno['paciente_id']}"][0]
    btn_prev.click().run()
    assert not at.exception
    with Session(entorno["engine"]) as s:
        med_u = s.get(type(pac.identificar_paciente(s, entorno["paciente_id"])), entorno["medico_id"])
        ult = ultimo_resumen_previo(s, med_u, entorno["paciente_id"])
        assert ult is not None and "SINTROM" in ult.contenido

    # C2/C4: generar resumen posterior desde la pestaña de consultas
    btn_post = [b for b in at.button if b.key == f"btn_resumen_post_{entorno['paciente_id']}"][0]
    btn_post.click().run()
    assert not at.exception
    with Session(entorno["engine"]) as s:
        res_guardado = s.exec(
            select(Resumen).where(Resumen.tipo == TipoResumen.POST_PACIENTE)
        ).first()
        assert res_guardado is not None and "Qué cambió" in res_guardado.contenido
