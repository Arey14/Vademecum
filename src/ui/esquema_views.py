"""Vistas de Streamlit del tratamiento: médico y paciente.

- Médico: da de alta pacientes (cada uno recibe un ID), abre consultas, indica medicación
  con autocompletado del vademécum (con chequeo previo de duplicidades e interacciones),
  sigue adherencia/eventos/alertas y genera resúmenes previo (médico) y posterior (paciente).
- Paciente: entra con su ID, tilda sus tomas en la agenda (C1), chatea con el asistente
  (B6), reporta eventos en texto libre (D2), descarga su calendario `.ics` y consulta su
  esquema en solo lectura (`src.agents.contexto_paciente.esquema_paciente`).

Toda escritura pasa por el servicio (`src.treatment.service` / `pacientes` / `esquema` /
`seguimiento`), que aplica los permisos en código. La UI no escribe en la base directamente.
"""
import html
import json
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

import pandas as pd
import streamlit as st
from pydantic import ValidationError
from sqlmodel import Session

from src.agents.agente_paciente import AgentePaciente
from src.agents.contexto_paciente import abrir_sesion_paciente, esquema_paciente
from src.agents.prospecto import LectorVademecum
from src.llm.cliente import ErrorLLM, crear_cliente
from src.llm.config import ErrorConfiguracion
from src.llm.estructurado import SalidaInvalida
from src.seguimiento.extractor import registrar_evento_paciente
from src.seguimiento.resumen import generar_resumen_previo, ultimo_resumen_previo
from src.seguimiento.resumen_posterior import generar_resumen_posterior, ultimo_resumen_posterior
from src.tools.buscador import buscar_medicamento
from src.treatment import pacientes as pac
from src.treatment import service
from src.treatment.adherence import CUMPLIDA, FUERA_DE_VENTANA, OMITIDA
from src.treatment.calendario import ics_paciente
from src.treatment.db import get_engine, init_db
from src.treatment.esquema import (
    chequear_contra_esquema,
    eventos_recientes,
    marcar_alerta_vista,
    medicacion_vigente,
    productos_con_principio,
    tomas_agenda,
)
from src.treatment.models import ConComida, EstadoToma, Origen, TipoPauta, Usuario, utcnow
from src.treatment.permissions import PermisoDenegado
from src.treatment.schedule import DEFAULT_TZ
from src.treatment.schemas import MedicacionInput
from src.treatment.service import ServicioError
from src.treatment.snapshots import digest_periodo
from src.treatment.vademecum import crear_resolver
from src.ui.theme import render_section_header, status_pill_html

UNIDADES = ["comprimido", "cápsula", "ml", "gotas", "sobre", "aplicación", "puff", "UI", "mg"]
PAUTAS = {
    "Horarios fijos": TipoPauta.HORARIOS_FIJOS,
    "Cada N horas": TipoPauta.CADA_N_HORAS,
    "A demanda (si hace falta)": TipoPauta.A_DEMANDA,
}
COMIDA = {
    "No indicado": ConComida.NO_INDICADO,
    "Indistinto": ConComida.INDISTINTO,
    "Con comida": ConComida.CON,
    "Sin comida (en ayunas)": ConComida.SIN,
}
VENTANAS_AGENDA = {
    "Hoy y últimas 24 h": (24, 1),
    "Últimas 24 h y próximos 3 días": (24, 3),
    "Últimas 24 h y próximos 7 días": (24, 7),
}
SEVERIDAD_BADGE = {
    "rojo": ("Severidad alta", "danger"),
    "amarillo": ("Severidad moderada", "warn"),
    "verde": ("Severidad baja", "ok"),
    "gris": ("Informativa", "neutral"),
}
TIPO_EVENTO_LABEL = {
    "toma_fuera_de_esquema": "Toma fuera de esquema",
    "sintoma": "Síntoma",
    "duda": "Duda",
    "otro": "Otro",
}
ERRORES_NEGOCIO = (ServicioError, PermisoDenegado)
ERRORES_LLM = (ErrorConfiguracion, ErrorLLM, SalidaInvalida)


@st.cache_resource
def _engine():
    return init_db(get_engine())


@st.cache_resource
def _resolver():
    return crear_resolver()


@st.cache_resource
def _lector_vademecum():
    return LectorVademecum()


def _session() -> Session:
    return Session(_engine())


def _cliente_llm():
    return crear_cliente(_engine())


def _mostrar_errores_validacion(e: ValidationError) -> None:
    for err in e.errors():
        campo = ".".join(str(x) for x in err.get("loc", ())) or "formulario"
        st.error(f"{campo}: {err.get('msg')}")


def _fmt(dt: datetime | None, zona: str) -> str:
    return dt.astimezone(ZoneInfo(zona)).strftime("%d/%m/%Y %H:%M") if dt else "—"


def _pct(valor: float | None) -> str:
    return "—" if valor is None else f"{round(valor * 100)} %"


def _mostrar_error_llm(e: Exception, accion: str) -> None:
    if isinstance(e, SalidaInvalida):
        st.error(
            f"No se pudo {accion}: el modelo no devolvió un formato válido. "
            "Si estás en `LLM_MODO=simulado`, configurá `local` o `groq` en `.env`."
        )
    else:
        st.error(f"No se pudo {accion}: {e}")


# --------------------------------------------------------------------------- #
# Médico
# --------------------------------------------------------------------------- #
def _seleccionar_medico() -> Usuario | None:
    with _session() as s:
        lista = pac.medicos(s)
    with st.expander("Registrar médico", expanded=not lista):
        nombre = st.text_input("Nombre del médico", key="nuevo_medico")
        if st.button("Registrar médico"):
            try:
                with _session() as s:
                    m = pac.registrar_medico(s, nombre)
                st.session_state["medico_id"] = m.id
                st.rerun()
            except ERRORES_NEGOCIO as e:
                st.error(str(e))
    if not lista:
        st.info("Registrá un médico para empezar.")
        return None
    ids = [m.id for m in lista]
    actual = st.session_state.get("medico_id")
    idx = ids.index(actual) if actual in ids else 0
    elegido = st.selectbox("Médico", lista, index=idx, format_func=lambda m: f"{m.nombre} (ID {m.id})")
    st.session_state["medico_id"] = elegido.id
    return elegido


def _seleccionar_paciente(medico: Usuario) -> Usuario | None:
    with _session() as s:
        lista = pac.pacientes_de(s, medico)
    col_alta, col_vinc = st.columns(2)
    with col_alta.expander("Dar de alta paciente", expanded=not lista):
        nombre = st.text_input("Nombre y apellido", key="nuevo_paciente")
        zona = st.text_input("Zona horaria", value=DEFAULT_TZ, key="zona_paciente")
        if st.button("Dar de alta"):
            try:
                with _session() as s:
                    p = pac.registrar_paciente(s, medico, nombre, zona)
                st.session_state["paciente_id"] = p.id
                st.session_state["alta_ok"] = p.id
                st.rerun()
            except ERRORES_NEGOCIO as e:
                st.error(str(e))
    with col_vinc.expander("Vincular paciente existente por ID"):
        pid = st.number_input("ID del paciente", min_value=1, step=1, key="vincular_id")
        if st.button("Vincular"):
            try:
                with _session() as s:
                    pac.vincular_paciente(s, medico, int(pid))
                st.session_state["paciente_id"] = int(pid)
                st.rerun()
            except ERRORES_NEGOCIO as e:
                st.error(str(e))

    if st.session_state.get("alta_ok"):
        st.success(f"Paciente creado con **ID {st.session_state.pop('alta_ok')}**. "
                   "Ese es el ID con el que el paciente accede a su chat.")
    if not lista:
        return None
    ids = [p.id for p in lista]
    actual = st.session_state.get("paciente_id")
    idx = ids.index(actual) if actual in ids else 0
    elegido = st.selectbox("Paciente", lista, index=idx, format_func=lambda p: f"ID {p.id} — {p.nombre}")
    st.session_state["paciente_id"] = elegido.id
    return elegido


def _tabla_esquema(meds, zona: str) -> pd.DataFrame:
    return pd.DataFrame([{
        "ID": m.id,
        "Producto": m.producto_nombre,
        "Principio activo": " + ".join(m.principios_activos) or "—",
        "Dosis": f"{m.dosis_cantidad:g} {m.dosis_unidad}",
        "Pauta": (", ".join(m.horarios_fijos) if m.tipo_pauta == TipoPauta.HORARIOS_FIJOS
                  else f"cada {m.cada_n_horas} h" if m.tipo_pauta == TipoPauta.CADA_N_HORAS
                  else f"a demanda (máx. {m.max_por_dia}/día)"),
        "Comida": m.con_comida.value,
        "Desde": _fmt(m.inicio, zona),
        "Hasta": _fmt(m.fin, zona) if m.fin else "crónico",
        "Indicaciones": m.indicaciones_medico or "",
        "Origen": "médico" if m.origen == Origen.MEDICO else "paciente",
    } for m in meds])


def _tab_esquema(medico: Usuario, paciente: Usuario) -> None:
    with _session() as s:
        meds = medicacion_vigente(s, medico, paciente.id)
    if not meds:
        st.info("El paciente no tiene medicación vigente.")
        return
    st.dataframe(_tabla_esquema(meds, paciente.zona_horaria), hide_index=True)
    propias = [m for m in meds if m.origen == Origen.MEDICO]
    if propias:
        c1, c2 = st.columns([3, 1])
        a_suspender = c1.selectbox("Suspender medicación", propias,
                                   format_func=lambda m: f"{m.id} · {m.producto_nombre}")
        c2.write("")
        if c2.button("Suspender", type="secondary"):
            try:
                with _session() as s:
                    service.suspender_medicacion(s, medico, a_suspender.id)
            except ERRORES_NEGOCIO as e:
                st.error(str(e))
                return
            st.session_state["flash"] = f"Se suspendió {a_suspender.producto_nombre}."
            st.rerun()


def _tab_seguimiento(medico: Usuario, paciente: Usuario) -> None:
    """Panel del médico (C2): adherencia, eventos, alertas y resumen previo (M9/C3)."""
    ahora = utcnow()
    with _session() as s:
        consultas = pac.consultas_de(s, medico, paciente.id)
        ultimo_previo = ultimo_resumen_previo(s, medico, paciente.id)

    opciones_periodo = ["Últimos 7 días", "Últimos 14 días", "Últimos 30 días"]
    if consultas:
        opciones_periodo.insert(0, "Desde última consulta")
    periodo_sel = st.selectbox("Período de seguimiento", opciones_periodo, key=f"periodo_seg_{paciente.id}")

    if periodo_sel == "Desde última consulta" and consultas:
        desde = consultas[0].fecha
    elif periodo_sel == "Últimos 7 días":
        desde = ahora - timedelta(days=7)
    elif periodo_sel == "Últimos 14 días":
        desde = ahora - timedelta(days=14)
    else:
        desde = ahora - timedelta(days=30)

    with _session() as s:
        digest = digest_periodo(s, medico, paciente.id, desde, ahora, ahora=ahora)

    st.caption(
        f"Período analizado: {digest['periodo']['desde'][:16].replace('T', ' ')} "
        f"a {digest['periodo']['hasta'][:16].replace('T', ' ')}"
    )

    # 1. Adherencia global y patrones
    adh = digest["adherencia"]
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Adherencia global", _pct(adh["adherencia"]),
              help="Tomas cumplidas dentro de ±60 min sobre tomas vencidas (D-10).")
    m2.metric("Cumplidas", adh["cumplidas"])
    m3.metric("Fuera de ventana", adh["fuera_de_ventana"])
    m4.metric("Omitidas", adh["omitidas"])
    if adh["total"] == 0:
        st.info(f"Todavía no hay tomas vencidas en este período (pendientes: {adh['pendientes']}).")
    else:
        st.caption(f"Total evaluadas: {adh['total']} — Pendientes aún no vencidas: {adh['pendientes']}")

    patrones = []
    if adh.get("peor_franja"):
        patrones.append(f"peor franja horaria: **{adh['peor_franja']}**")
    if adh.get("peor_dia"):
        patrones.append(f"peor día: **{adh['peor_dia']}**")
    if patrones:
        st.warning("Patrón detectado por código (al menos 3 tomas): " + ", ".join(patrones) + ".")

    col_franja, col_med = st.columns(2)
    with col_franja:
        st.markdown("**Adherencia por franja horaria**")
        if adh["por_franja"]:
            st.dataframe(pd.DataFrame([{
                "Franja": f,
                "Adherencia": _pct(c["adherencia"]),
                "Cumplidas": c["cumplidas"],
                "Fuera vent.": c["fuera_de_ventana"],
                "Omitidas": c["omitidas"],
            } for f, c in adh["por_franja"].items()]), hide_index=True)
        else:
            st.caption("Sin datos por franja en este período.")
    with col_med:
        st.markdown("**Adherencia por medicamento**")
        if adh["por_producto"]:
            st.dataframe(pd.DataFrame([{
                "Medicamento": p["producto"],
                "Adherencia": _pct(p["adherencia"]),
                "Cumplidas": p["cumplidas"],
                "Fuera vent.": p["fuera_de_ventana"],
                "Omitidas": p["omitidas"],
            } for p in adh["por_producto"]]), hide_index=True)
        else:
            st.caption("Sin datos por medicamento en este período.")

    if adh["por_dia_semana"]:
        with st.expander("Desglose por día de la semana"):
            st.dataframe(pd.DataFrame([{
                "Día": d,
                "Adherencia": _pct(c["adherencia"]),
                "Cumplidas": c["cumplidas"],
                "Fuera vent.": c["fuera_de_ventana"],
                "Omitidas": c["omitidas"],
            } for d, c in adh["por_dia_semana"].items()]), hide_index=True)

    # 2. Alertas del período
    st.markdown("---")
    st.markdown("**Alertas del período**")
    alertas = digest["alertas"]
    if not alertas:
        st.caption("Sin alertas registradas en este período.")
    else:
        for a in alertas:
            aid = int(a["id"].split(":")[1])
            sev_label, sev_variant = SEVERIDAD_BADGE.get(a["severidad"], (a["severidad"], "neutral"))
            estado_txt = "revisada" if a["visto_por_medico"] else "sin revisar"
            c_txt, c_btn = st.columns([5, 1])
            with c_txt:
                st.markdown(
                    status_pill_html(sev_label, sev_variant)
                    + f" &nbsp;<strong>{html.escape(a['tipo'])}</strong> "
                    + f"(<code>{html.escape(a['id'])}</code>, {html.escape(estado_txt)}) — "
                    + html.escape(" / ".join(a["entre"])),
                    unsafe_allow_html=True,
                )
                st.markdown(a["explicacion"])
            if not a["visto_por_medico"]:
                if c_btn.button("Marcar vista", key=f"alerta_vista_{aid}"):
                    try:
                        with _session() as s:
                            marcar_alerta_vista(s, medico, aid)
                    except ERRORES_NEGOCIO as e:
                        st.error(str(e))
                    else:
                        st.session_state["flash"] = f"Alerta {a['id']} marcada como vista."
                        st.rerun()

    # 3. Eventos reportados por el paciente
    st.markdown("---")
    st.markdown("**Eventos reportados por el paciente**")
    eventos = digest["eventos"]
    if not eventos:
        st.caption("Sin eventos reportados en este período.")
    else:
        st.dataframe(pd.DataFrame([{
            "ID": e["id"],
            "Fecha": (e["fecha"] or "")[:16].replace("T", " "),
            "Tipo": TIPO_EVENTO_LABEL.get(e["tipo"], e["tipo"]),
            "Mensaje del paciente": e["texto"],
            "Sustancias": ", ".join(e["sustancias"]) if e["sustancias"] else "—",
            "Síntoma": e["sintoma"] or "—",
            "Revisión": e["estado_revision"],
        } for e in eventos]), hide_index=True)
        if digest["eventos_no_listados"]:
            st.caption(f"Se muestran los primeros {len(eventos)}; quedaron {digest['eventos_no_listados']} sin listar.")

    # 4. Resumen previo a la consulta (LLM sobre digest verificado)
    st.markdown("---")
    st.markdown("**Resumen previo a la consulta (LLM verificado)**")
    if st.button("Generar resumen previo", type="primary", key=f"btn_resumen_previo_{paciente.id}"):
        try:
            with st.spinner("Generando resumen previo verificado..."):
                with _session() as s:
                    resumen, _ = generar_resumen_previo(
                        s, _cliente_llm(), medico, paciente.id, desde=desde, hasta=ahora, ahora=ahora
                    )
        except ERRORES_NEGOCIO as e:
            st.error(f"{e} Registrá primero una consulta en la pestaña 'Consultas'.")
        except ERRORES_LLM as e:
            _mostrar_error_llm(e, "generar el resumen previo")
        else:
            st.session_state["flash"] = f"Resumen previo generado (ID {resumen.id})."
            st.rerun()

    if ultimo_previo is not None:
        with st.container(border=True):
            st.markdown(
                f"**Último resumen previo** ({_fmt(ultimo_previo.creado_en, paciente.zona_horaria)}), "
                f"período {_fmt(ultimo_previo.periodo_desde, paciente.zona_horaria)[:10]} a "
                f"{_fmt(ultimo_previo.periodo_hasta, paciente.zona_horaria)[:10]}"
            )
            for linea in ultimo_previo.contenido.splitlines():
                st.markdown(linea)
            if ultimo_previo.hechos_fuente:
                st.caption("Hechos citados verificados: " + ", ".join(ultimo_previo.hechos_fuente))
    else:
        st.caption("Todavía no se generó un resumen previo para este paciente.")


def _tab_consultas(medico: Usuario, paciente: Usuario) -> None:
    zona = ZoneInfo(paciente.zona_horaria)
    with st.form("form_consulta", clear_on_submit=True):
        diagnostico = st.text_input("Diagnóstico")
        notas = st.text_area("Notas", height=80)
        tiene_proxima = st.checkbox("Agendar próxima consulta")
        c1, c2 = st.columns(2)
        prox_fecha = c1.date_input("Fecha próxima consulta", value=datetime.now(zona).date() + timedelta(days=30))
        prox_hora = c2.time_input("Hora", value=time(9, 0))
        if st.form_submit_button("Registrar consulta"):
            proxima = datetime.combine(prox_fecha, prox_hora, tzinfo=zona) if tiene_proxima else None
            try:
                with _session() as s:
                    c = pac.abrir_consulta(s, medico, paciente.id, diagnostico, notas, proxima)
            except ERRORES_NEGOCIO as e:
                st.error(str(e))
            else:
                st.session_state["consulta_id"] = c.id
                st.session_state["flash"] = f"Consulta {c.id} registrada."
                st.rerun()
    with _session() as s:
        consultas = pac.consultas_de(s, medico, paciente.id)
        ultimo_post = ultimo_resumen_posterior(s, medico, paciente.id)
    if consultas:
        st.dataframe(pd.DataFrame([{
            "ID": c.id, "Fecha": _fmt(c.fecha, paciente.zona_horaria), "Diagnóstico": c.diagnostico or "",
            "Próxima": _fmt(c.proxima_consulta, paciente.zona_horaria), "Notas": c.notas or "",
        } for c in consultas]), hide_index=True)

        st.markdown("---")
        st.markdown("**Resumen posterior para el paciente**")
        c_sel, c_btn = st.columns([3, 1])
        consulta_res = c_sel.selectbox(
            "Consulta para resumir",
            consultas,
            key=f"consulta_resumen_{paciente.id}",
            format_func=lambda c: f"Consulta {c.id} ({_fmt(c.fecha, paciente.zona_horaria)}) — {c.diagnostico or 's/diagnóstico'}",
        )
        c_btn.write("")
        if c_btn.button("Resumen para el paciente", type="primary", key=f"btn_resumen_post_{paciente.id}"):
            try:
                with st.spinner("Generando resumen posterior para el paciente..."):
                    with _session() as s:
                        res, _ = generar_resumen_posterior(s, _cliente_llm(), medico, consulta_res.id)
            except ERRORES_NEGOCIO as e:
                st.error(str(e))
            except ERRORES_LLM as e:
                _mostrar_error_llm(e, "generar el resumen para el paciente")
            else:
                st.session_state["flash"] = f"Resumen posterior generado (ID {res.id}). Ya es visible para el paciente."
                st.rerun()

        if ultimo_post is not None:
            with st.container(border=True):
                st.markdown(f"**Último resumen enviado al paciente** ({_fmt(ultimo_post.creado_en, paciente.zona_horaria)})")
                for linea in ultimo_post.contenido.splitlines():
                    st.markdown(linea)
                st.caption("El paciente ve este mismo texto en su vista 'Paciente: mi tratamiento'.")


def _candidatos(texto: str) -> tuple[list[dict], str]:
    """Productos para el selector, a partir de lo que escribió el médico."""
    res = buscar_medicamento(texto, k=10)
    if res.estado == "no_encontrado":
        return [], res.mensaje or f"No se encontró {texto!r} en el vademécum."
    productos, vistos = [], set()
    for c in res.candidatos:
        if c.tipo == "producto" and c.ref not in vistos:
            productos.append({"producto_ref": c.ref, "nombre": c.nombre, "laboratorio": c.laboratorio,
                              "principios_activos": list(c.principios_activos)})
            vistos.add(c.ref)
        elif c.tipo == "sustancia":
            for p in productos_con_principio(c.nombre):
                if p["producto_ref"] not in vistos:
                    productos.append(p)
                    vistos.add(p["producto_ref"])
    return productos, res.mensaje


def _mostrar_chequeo(chequeo: dict, para_paciente: bool = False) -> bool:
    """Muestra el chequeo; devuelve True si hay algo que requiere atención/confirmación."""
    for a in chequeo["avisos"]:
        st.warning(a)
    for d in chequeo["duplicidades"]:
        st.error(f"**Duplicidad de principio activo:** {d['principio_activo']} ya está en "
                 f"{d['con']} (med:{d['medicacion_id']}).")
    for i in chequeo["interacciones"]:
        st.warning(f"**Interacción documentada:** {i['principio_nuevo']} con {i['principio_existente']} "
                   f"({i['con']})" + ("" if para_paciente else f"\n\n{i['detalle']}"))
    if chequeo["sin_informacion"]:
        st.info("Sin información de interacciones en el vademécum para: "
                + ", ".join(chequeo["sin_informacion"]) + ". Que no aparezcan interacciones no implica que no existan.")
    hay = bool(chequeo["duplicidades"] or chequeo["interacciones"] or chequeo["avisos"])
    if not hay and not chequeo["sin_informacion"]:
        if para_paciente:
            st.info(
                "No se encontraron duplicidades ni interacciones registradas en la base con tu esquema vigente. "
                "Esto no significa que sea seguro tomarlo sin consultar: hablalo con tu médico o en la farmacia."
            )
        else:
            st.success("Sin duplicidades ni interacciones documentadas con el esquema vigente.")
    elif para_paciente:
        st.caption("Consultá siempre con tu médico antes de tomar o repetir esta medicación.")
    if not para_paciente:
        st.caption("Las interacciones todavía no tienen severidad (H-07): revisar la evidencia.")
    return hay


def _tab_indicar(medico: Usuario, paciente: Usuario) -> None:
    zona = ZoneInfo(paciente.zona_horaria)
    if st.session_state.pop("limpiar_busqueda", False):  # tras indicar, antes de crear el widget
        st.session_state["busqueda_med"] = ""
    texto = st.text_input("Buscar medicamento (marca o principio activo)", key="busqueda_med",
                          placeholder="ej. Sintrom, Tafirol 1g, enalapril")
    if len(texto.strip()) < 3:
        st.caption("Escribí al menos 3 letras.")
        return
    productos, mensaje = _candidatos(texto)
    if not productos:
        st.warning(mensaje)
        return
    if mensaje:
        st.caption(mensaje)
    producto = st.selectbox(
        "Producto", productos, key="producto_sel",
        format_func=lambda p: (f"{p['nombre']} — {p['laboratorio'] or 's/lab'} · "
                               f"{' + '.join(p['principios_activos']) or 'sin principio activo'} [{p['producto_ref']}]"),
    )

    with _session() as s:
        vigentes = medicacion_vigente(s, medico, paciente.id)
        consultas = pac.consultas_de(s, medico, paciente.id)
    st.markdown("**Chequeo contra el esquema vigente**")
    requiere_confirmacion = _mostrar_chequeo(
        chequear_contra_esquema(vigentes, producto["nombre"], producto["principios_activos"])
    )

    st.markdown("**Indicación**")
    c1, c2 = st.columns(2)
    dosis = c1.number_input("Dosis por toma", min_value=0.0, value=1.0, step=0.5)
    unidad = c2.selectbox("Unidad", UNIDADES)

    pauta = PAUTAS[st.radio("Pauta", list(PAUTAS), horizontal=True)]
    horarios, cada_n, max_dia = [], None, None
    if pauta == TipoPauta.HORARIOS_FIJOS:
        horarios = [h.strip() for h in st.text_input("Horarios (HH:MM, separados por coma)", "08:00, 20:00").split(",")
                    if h.strip()]
    elif pauta == TipoPauta.CADA_N_HORAS:
        cada_n = int(st.number_input("Cada cuántas horas", min_value=1, max_value=72, value=8))
    else:
        max_dia = int(st.number_input("Máximo de tomas por día", min_value=1, max_value=24, value=3))

    comida = COMIDA[st.radio("Con respecto a las comidas", list(COMIDA), horizontal=True)]
    indicaciones = st.text_area("Indicaciones para el paciente", height=80,
                                placeholder="ej. tomar con un vaso de agua; no tomar alcohol")

    c1, c2, c3 = st.columns(3)
    ahora_local = datetime.now(zona)
    f_inicio = c1.date_input("Inicio", value=ahora_local.date())
    h_inicio = c2.time_input("Hora de inicio", value=time(ahora_local.hour, 0))
    cronico = c3.checkbox("Tratamiento crónico", value=False)
    duracion = None if cronico else int(st.number_input("Duración (días)", min_value=1, value=7))
    unidades_caja = st.number_input("Unidades por caja (opcional, 0 = no informar)", min_value=0, value=0)

    opciones_consulta = [None] + consultas
    idx = next((i for i, c in enumerate(opciones_consulta)
                if c is not None and c.id == st.session_state.get("consulta_id")), 1 if consultas else 0)
    consulta = st.selectbox("Asociar a la consulta", opciones_consulta, index=idx,
                            format_func=lambda c: "Sin consulta" if c is None
                            else f"{c.id} · {_fmt(c.fecha, paciente.zona_horaria)} · {c.diagnostico or 's/diagnóstico'}")

    confirmado = True
    if requiere_confirmacion:
        confirmado = st.checkbox("Revisé las advertencias y quiero indicarlo igual")

    if st.button("Indicar medicación", type="primary", disabled=not confirmado):
        try:
            data = MedicacionInput(
                paciente_id=paciente.id, producto_ref=producto["producto_ref"],
                dosis_cantidad=dosis, dosis_unidad=unidad, tipo_pauta=pauta,
                horarios_fijos=horarios, cada_n_horas=cada_n, max_por_dia=max_dia,
                con_comida=comida, indicaciones_medico=indicaciones.strip() or None,
                inicio=datetime.combine(f_inicio, h_inicio, tzinfo=zona),
                duracion_dias=duracion, unidades_por_caja=int(unidades_caja) or None,
            )
        except (ValidationError, ValueError) as e:
            if isinstance(e, ValidationError):
                _mostrar_errores_validacion(e)
            else:
                st.error(str(e))
            return
        try:
            with _session() as s:
                med = service.indicar_medicacion(s, medico, data, _resolver(),
                                                 consulta_id=consulta.id if consulta else None)
        except ERRORES_NEGOCIO as e:
            st.error(str(e))
            return
        st.session_state["flash"] = f"Se indicó {med.producto_nombre} (med:{med.id})."
        st.session_state["limpiar_busqueda"] = True
        st.rerun()


def render_medico_view() -> None:
    render_section_header(
        "Esquema del paciente",
        "Vista clínica para indicar medicación, controlar interacciones y seguir la adherencia.",
    )
    medico = _seleccionar_medico()
    if medico is None:
        return
    paciente = _seleccionar_paciente(medico)
    if paciente is None:
        st.info("Dá de alta un paciente para cargarle un esquema.")
        return
    if st.session_state.get("flash"):
        st.success(st.session_state.pop("flash"))
    tab_esq, tab_seg, tab_ind, tab_cons = st.tabs([
        "Esquema vigente",
        "Seguimiento",
        "Indicar medicación",
        "Consultas",
    ])
    with tab_esq:
        _tab_esquema(medico, paciente)
    with tab_seg:
        _tab_seguimiento(medico, paciente)
    with tab_ind:
        _tab_indicar(medico, paciente)
    with tab_cons:
        _tab_consultas(medico, paciente)


# --------------------------------------------------------------------------- #
# Paciente
# --------------------------------------------------------------------------- #
def _badge_toma(toma: dict, zona: ZoneInfo) -> str:
    estado = toma["estado"]
    clase = toma["clase"]
    if estado == EstadoToma.TOMADA:
        hora_real = toma["fecha_hora_real"].astimezone(zona).strftime("%H:%M") if toma["fecha_hora_real"] else ""
        suf = f" ({hora_real})" if hora_real else ""
        if clase == FUERA_DE_VENTANA:
            return status_pill_html(f"Fuera de horario{suf}", "warn")
        return status_pill_html(f"Tomada{suf}", "ok")
    if estado == EstadoToma.OMITIDA:
        return status_pill_html("Omitida", "danger")
    if clase == OMITIDA:
        return status_pill_html("Sin registrar (vencida)", "warn")
    return status_pill_html("Pendiente", "neutral")


def _tab_agenda_paciente(yo: Usuario, esquema: dict, ics: str) -> None:
    """Agenda del paciente con registro de tomas y exportación `.ics`."""
    zona = ZoneInfo(yo.zona_horaria)
    ventana_lbl = st.selectbox("Mostrar tomas", list(VENTANAS_AGENDA), key=f"agenda_win_{yo.id}")
    horas_atras, dias_adelante = VENTANAS_AGENDA[ventana_lbl]

    with _session() as s:
        tomas = tomas_agenda(s, yo, yo.id, horas_atras=horas_atras, dias_adelante=dias_adelante)

    if not tomas:
        st.info("No hay tomas programadas en esta ventana.")
    else:
        por_dia: dict[str, list[dict]] = {}
        for t in tomas:
            dia = t["prevista"].astimezone(zona).strftime("%d/%m/%Y")
            por_dia.setdefault(dia, []).append(t)

        for dia, items in por_dia.items():
            st.markdown(f"**{dia}**")
            for t in items:
                hora = t["prevista"].astimezone(zona).strftime("%H:%M")
                comida_txt = (
                    f" — {t['con_comida']}" if t["con_comida"] != ConComida.NO_INDICADO.value else ""
                )
                with st.container(border=True):
                    c_info, c_ok, c_om = st.columns([4, 1, 1])
                    c_info.markdown(
                        f"""
                        <div class="dose-toma-meta">
                            <div class="dose-toma-meta__head">
                                <span class="dose-mono-time">{html.escape(hora)}</span>
                                <span class="dose-toma-meta__name">{html.escape(t['producto'])}</span>
                                <span class="dose-toma-meta__dose">{html.escape(str(t['dosis']) + comida_txt)}</span>
                            </div>
                            <div>{_badge_toma(t, zona)}</div>
                        </div>
                        """,
                        unsafe_allow_html=True,
                    )
                    if c_ok.button(
                        "Tomada",
                        key=f"toma_ok_{t['id']}",
                        disabled=(t["estado"] == EstadoToma.TOMADA),
                        use_container_width=True,
                    ):
                        try:
                            with _session() as s:
                                service.registrar_toma(s, yo, t["id"], EstadoToma.TOMADA)
                        except ERRORES_NEGOCIO as e:
                            st.error(str(e))
                        else:
                            st.session_state["flash_paciente"] = f"Toma de {t['producto']} ({hora}) marcada como tomada."
                            st.rerun()
                    if c_om.button(
                        "No la tomé",
                        key=f"toma_om_{t['id']}",
                        disabled=(t["estado"] == EstadoToma.OMITIDA),
                        use_container_width=True,
                    ):
                        try:
                            with _session() as s:
                                service.registrar_toma(s, yo, t["id"], EstadoToma.OMITIDA)
                        except ERRORES_NEGOCIO as e:
                            st.error(str(e))
                        else:
                            st.session_state["flash_paciente"] = f"Toma de {t['producto']} ({hora}) marcada como omitida."
                            st.rerun()

    a_demanda = [m["producto"] for m in esquema["medicacion_vigente"] if str(m["pauta"]).startswith("a demanda")]
    if a_demanda:
        st.caption("Medicación a demanda (sin horarios fijos): " + ", ".join(a_demanda) + ".")

    if esquema["proxima_consulta"]:
        st.markdown(f"Próxima consulta: **{esquema['proxima_consulta'][:16].replace('T', ' ')}**")

    if "BEGIN:VEVENT" in ics:
        st.download_button(
            "Agregar mis tomas de los próximos 7 días y la consulta a mi calendario (.ics)",
            data=ics.encode("utf-8"),
            file_name="medicamentia.ics",
            mime="text/calendar",
        )
        st.caption("Se abre con Google Calendar, el calendario del celular u Outlook, y te avisa a la hora "
                   "de cada toma. Si cambia tu medicación, volvé a descargarlo.")


def _estado_chat(paciente_id: int) -> dict:
    """Historial del chat en memoria de la sesión Streamlit, aislado por `paciente_id`."""
    chats = st.session_state.setdefault("chats_paciente", {})
    return chats.setdefault(paciente_id, {"visible": [], "mensajes": None, "turnos": 0})


def _tab_chat_paciente(yo: Usuario) -> None:
    """Chat del paciente conectado a `AgentePaciente` (B6)."""
    try:
        cliente_info = _cliente_llm()
        etiqueta = f"{cliente_info.principal.nombre}:{cliente_info.principal.modelo}"
        if cliente_info.respaldo:
            etiqueta += f" (respaldo: {cliente_info.respaldo.nombre}:{cliente_info.respaldo.modelo})"
    except ErrorConfiguracion as e:
        st.error(f"Error de configuración del LLM: {e}")
        st.caption("Revisá `.env` (ver `.env.example` y `docs/LLM.md`).")
        return

    c_info, c_reset = st.columns([4, 1])
    c_info.caption(f"Modelo activo: `{etiqueta}` — Las tomas se registran en la pestaña Mi agenda.")
    if c_reset.button("Nueva conversación", key=f"chat_reset_{yo.id}"):
        st.session_state.get("chats_paciente", {}).pop(yo.id, None)
        st.rerun()

    if cliente_info.principal.nombre == "simulado":
        st.info(
            "El asistente está en **modo simulado** (`LLM_MODO=simulado`). "
            "Para chatear con un modelo real, configurá `local` (3090) o `groq` en `.env`."
        )

    estado = _estado_chat(yo.id)
    if not estado["visible"]:
        st.caption(
            "Podés preguntar sobre los medicamentos de tu esquema (para qué sirven, cómo tomarlos, "
            "efectos adversos) o consultar si algún medicamento fuera de tu esquema tiene interacciones registradas."
        )

    for item in estado["visible"]:
        with st.chat_message(item["role"]):
            st.markdown(item["texto"])
            if item["role"] == "assistant" and item.get("meta"):
                meta = item["meta"]
                with st.expander("Detalle técnico (herramientas y tokens)"):
                    st.caption(
                        f"corte: `{meta['corte']}`, llamadas LLM: {meta['llamadas_llm']}, "
                        f"tokens: {meta['tokens_in']} in / {meta['tokens_out']} out, "
                        f"latencia: {meta['latencia_ms']} ms"
                        + (", usó respaldo" if meta["uso_respaldo"] else "")
                    )
                    if meta["herramientas"]:
                        for h in meta["herramientas"]:
                            st.code(
                                f"{h['nombre']}({json.dumps(h['argumentos'], ensure_ascii=False)}) "
                                f"[ok={h['ok']}]\n→ {json.dumps(h['resultado'], ensure_ascii=False)[:400]}",
                                language="text",
                            )
                    else:
                        st.caption("No usó herramientas en este turno.")

    prompt = st.chat_input(
        "Preguntá sobre tus medicamentos...",
        key=f"chat_input_{yo.id}",
    )
    if prompt:
        with st.spinner("Consultando el vademécum y tu esquema..."):
            with _session() as s:
                agente = AgentePaciente.abrir(s, yo.id, _cliente_llm(), lector=_lector_vademecum())
                if estado["mensajes"] is not None:
                    agente.mensajes = list(estado["mensajes"])
                    agente.turnos = estado["turnos"]
                turno = agente.responder(prompt)
                estado["mensajes"] = list(agente.mensajes)
                estado["turnos"] = agente.turnos

        estado["visible"].append({"role": "user", "texto": prompt})
        estado["visible"].append({
            "role": "assistant",
            "texto": turno.texto,
            "meta": {
                "corte": turno.corte,
                "llamadas_llm": turno.llamadas_llm,
                "tokens_in": turno.tokens_in,
                "tokens_out": turno.tokens_out,
                "latencia_ms": turno.latencia_ms,
                "uso_respaldo": turno.uso_respaldo,
                "herramientas": [
                    {"nombre": h.nombre, "argumentos": h.argumentos, "resultado": h.resultado, "ok": h.ok}
                    for h in turno.herramientas
                ],
            },
        })
        st.rerun()


def _tab_eventos_paciente(yo: Usuario) -> None:
    """Reporte de eventos en texto libre (D2): guardar → extraer → chequear esquema → alerta."""
    st.markdown("Contale al sistema si tomaste algún medicamento fuera de tu esquema o si tuviste algún síntoma.")
    with st.form(f"form_evento_pac_{yo.id}", clear_on_submit=True):
        texto = st.text_area(
            "¿Qué pasó?",
            height=90,
            placeholder="ej. me tomé un ibupirac ayer porque me dolía la cabeza",
        )
        enviar = st.form_submit_button("Registrar y analizar", type="primary")

    if enviar:
        try:
            with st.spinner("Analizando mensaje y chequeando contra tu esquema..."):
                with _session() as s:
                    res = registrar_evento_paciente(s, yo, texto, _cliente_llm())
        except ERRORES_NEGOCIO as e:
            st.error(str(e))
        else:
            st.session_state[f"ultimo_evento_res_{yo.id}"] = {
                "evento_id": res["evento"].id,
                "tipo": res["evento"].tipo.value,
                "resuelto": res["resuelto"].to_dict() if res["resuelto"] else None,
                "chequeo": res["chequeo"],
                "n_alertas": len(res["alertas"]),
                "error_llm": res["error_llm"],
            }
            st.rerun()

    ultimo = st.session_state.get(f"ultimo_evento_res_{yo.id}")
    if ultimo:
        if ultimo["error_llm"]:
            st.warning(
                f"Tu mensaje quedó guardado (evento:{ultimo['evento_id']}), pero no se pudo analizar "
                f"automáticamente con el LLM ({ultimo['error_llm']}). Tu médico igual lo verá en el seguimiento."
            )
        else:
            r = ultimo["resuelto"]
            ext = r["extraido"]
            st.success(
                f"Evento registrado (`evento:{ultimo['evento_id']}`): "
                f"**{TIPO_EVENTO_LABEL.get(ultimo['tipo'], ultimo['tipo'])}**"
                + (f" · medicamento: **{ext['medicamento_normalizado'] or ext['medicamento_mencionado']}**"
                   if (ext["medicamento_normalizado"] or ext["medicamento_mencionado"]) else "")
                + (f" · síntoma: **{ext['sintoma']}**" if ext["sintoma"] else "")
            )
            if r["requiere_confirmacion"]:
                st.warning(
                    "El nombre del medicamento no se pudo resolver con certeza en el vademécum "
                    "(queda marcado para confirmar con tu médico)."
                )
            elif ultimo["chequeo"] is not None:
                _mostrar_chequeo(ultimo["chequeo"], para_paciente=True)
                if ultimo["n_alertas"]:
                    st.info(f"Se registraron {ultimo['n_alertas']} alerta(s) visibles para tu médico.")

    st.markdown("---")
    st.markdown("**Tus eventos registrados**")
    with _session() as s:
        evs = eventos_recientes(s, yo, yo.id, limite=20)
    if not evs:
        st.caption("Todavía no registraste eventos.")
    else:
        st.dataframe(pd.DataFrame([{
            "ID": f"evento:{e.id}",
            "Fecha": _fmt(e.fecha_evento, yo.zona_horaria),
            "Tipo": TIPO_EVENTO_LABEL.get(e.tipo.value, e.tipo.value),
            "Mensaje": e.texto_original,
            "Sustancias": ", ".join((e.extraccion or {}).get("sustancias") or []) or "—",
            "Revisión": e.estado_revision.value,
        } for e in evs]), hide_index=True)


def _tab_esquema_paciente(esquema: dict) -> None:
    st.caption("Tu medicación la indica tu médico. Desde acá no se puede modificar.")
    if not esquema["medicacion_vigente"]:
        st.info("Todavía no tenés medicación cargada.")
    for m in esquema["medicacion_vigente"]:
        with st.container(border=True):
            hasta_txt = f" — hasta {m['hasta'][:10]}" if m["hasta"] else ""
            posology = f"{m['dosis']} — {m['pauta']} — comida: {m['con_comida']}{hasta_txt}"
            note_html = (
                f'<div class="dose-pharmacy-label__note">{html.escape(m["indicaciones_del_medico"])}</div>'
                if m["indicaciones_del_medico"]
                else ""
            )
            st.markdown(
                f"""
                <div class="dose-pharmacy-label">
                    <div class="dose-pharmacy-label__head">
                        <span class="dose-pharmacy-label__name">{html.escape(m['producto'])}</span>
                        <span class="dose-pharmacy-label__ing">{html.escape(', '.join(m['principios_activos']))}</span>
                    </div>
                    <div class="dose-pharmacy-label__posology">{html.escape(posology)}</div>
                    {note_html}
                </div>
                """,
                unsafe_allow_html=True,
            )
    if esquema["proximas_tomas"]:
        st.markdown("**Próximas tomas**")
        st.table(pd.DataFrame([{"Cuándo": t["cuando"][:16].replace("T", " "), "Medicamento": t["medicamento"]}
                               for t in esquema["proximas_tomas"]]))
    if esquema["proxima_consulta"]:
        st.markdown(f"Próxima consulta: **{esquema['proxima_consulta'][:16].replace('T', ' ')}**")

    with st.expander("Contexto que recibe el agente del paciente (JSON)"):
        st.code(json.dumps(esquema, ensure_ascii=False, indent=2), language="json")


def render_paciente_view() -> None:
    render_section_header(
        "Mi tratamiento",
        "Consultá tus horarios del día, registrá tus tomas y chateá con el asistente farmacológico.",
    )
    sesion = st.session_state.get("sesion_paciente")
    if sesion is None:
        pid = st.number_input("Ingresá tu ID de paciente", min_value=1, step=1)
        if st.button("Ingresar", type="primary"):
            try:
                with _session() as s:
                    st.session_state["sesion_paciente"] = abrir_sesion_paciente(s, int(pid))
                st.rerun()
            except ServicioError as e:
                st.error(str(e))
        st.caption("El ID te lo da tu médico al darte de alta.")
        return

    c1, c2 = st.columns([4, 1])
    c1.markdown(f"Hola, **{sesion.nombre}** (ID {sesion.paciente_id})")
    if c2.button("Salir"):
        st.session_state.get("chats_paciente", {}).pop(sesion.paciente_id, None)
        del st.session_state["sesion_paciente"]
        st.rerun()

    if st.session_state.get("flash_paciente"):
        st.success(st.session_state.pop("flash_paciente"))

    with _session() as s:
        esquema = esquema_paciente(s, sesion)
        yo = pac.identificar_paciente(s, sesion.paciente_id)
        ics = ics_paciente(s, yo, yo.id, dias=7)
        resumen = ultimo_resumen_posterior(s, yo, yo.id)

    if resumen is not None:
        with st.container(border=True):
            st.markdown(f"**Lo que te indicó tu médico** ({_fmt(resumen.creado_en, yo.zona_horaria)[:10]})")
            for linea in resumen.contenido.splitlines():
                st.markdown(linea)
            st.caption("Resumen escrito por el asistente a partir de lo que cargó tu médico.")

    tab_agenda, tab_chat, tab_evento, tab_esq = st.tabs([
        "Mi agenda",
        "Chat asistente",
        "Reportar evento",
        "Mi esquema",
    ])
    with tab_agenda:
        _tab_agenda_paciente(yo, esquema, ics)
    with tab_chat:
        _tab_chat_paciente(yo)
    with tab_evento:
        _tab_eventos_paciente(yo)
    with tab_esq:
        _tab_esquema_paciente(esquema)
