"""Vistas de Streamlit del tratamiento: formulario del médico y acceso del paciente por ID.

- Médico: da de alta pacientes (cada uno recibe un ID), abre consultas e indica medicación
  con el autocompletado del vademécum. Antes de indicar ve las duplicidades e
  interacciones del producto contra el esquema vigente. Puede suspender lo que indicó.
- Paciente: entra con su ID y ve su esquema en solo lectura; es exactamente lo que recibe
  el agente del paciente (`src.agents.contexto_paciente.esquema_paciente`).

Toda escritura pasa por el servicio (`src.treatment.service` / `pacientes`), que aplica
los permisos. La UI no escribe en la base directamente.
"""
import json
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

import pandas as pd
import streamlit as st
from pydantic import ValidationError
from sqlmodel import Session

from src.agents.contexto_paciente import abrir_sesion_paciente, esquema_paciente
from src.seguimiento.resumen_posterior import ultimo_resumen_posterior
from src.tools.buscador import buscar_medicamento
from src.treatment import pacientes as pac
from src.treatment import service
from src.treatment.calendario import ics_paciente
from src.treatment.db import get_engine, init_db
from src.treatment.esquema import chequear_contra_esquema, medicacion_vigente, productos_con_principio
from src.treatment.models import ConComida, Origen, TipoPauta, Usuario
from src.treatment.permissions import PermisoDenegado
from src.treatment.schedule import DEFAULT_TZ
from src.treatment.schemas import MedicacionInput
from src.treatment.service import ServicioError
from src.treatment.vademecum import crear_resolver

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
ERRORES_NEGOCIO = (ServicioError, PermisoDenegado)


@st.cache_resource
def _engine():
    return init_db(get_engine())


@st.cache_resource
def _resolver():
    return crear_resolver()


def _session() -> Session:
    return Session(_engine())


def _mostrar_errores_validacion(e: ValidationError) -> None:
    for err in e.errors():
        campo = ".".join(str(x) for x in err.get("loc", ())) or "formulario"
        st.error(f"{campo}: {err.get('msg')}")


def _fmt(dt: datetime | None, zona: str) -> str:
    return dt.astimezone(ZoneInfo(zona)).strftime("%d/%m/%Y %H:%M") if dt else "—"


# --------------------------------------------------------------------------- #
# Médico
# --------------------------------------------------------------------------- #
def _seleccionar_medico() -> Usuario | None:
    with _session() as s:
        lista = pac.medicos(s)
    with st.expander("➕ Registrar médico", expanded=not lista):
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
    with col_alta.expander("➕ Dar de alta paciente", expanded=not lista):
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
    with col_vinc.expander("🔗 Vincular paciente existente por ID"):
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
    elegido = st.selectbox("Paciente", lista, index=idx, format_func=lambda p: f"ID {p.id} · {p.nombre}")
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
    if consultas:
        st.dataframe(pd.DataFrame([{
            "ID": c.id, "Fecha": _fmt(c.fecha, paciente.zona_horaria), "Diagnóstico": c.diagnostico or "",
            "Próxima": _fmt(c.proxima_consulta, paciente.zona_horaria), "Notas": c.notas or "",
        } for c in consultas]), hide_index=True)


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


def _mostrar_chequeo(chequeo: dict) -> bool:
    """Muestra el chequeo; devuelve True si hay algo que el médico tiene que confirmar."""
    for a in chequeo["avisos"]:
        st.warning(f"⚠️ {a}")
    for d in chequeo["duplicidades"]:
        st.error(f"🔁 **Duplicidad de principio activo:** {d['principio_activo']} ya está en "
                 f"{d['con']} (med:{d['medicacion_id']}).")
    for i in chequeo["interacciones"]:
        st.warning(f"⚡ **Interacción documentada:** {i['principio_nuevo']} ↔ {i['principio_existente']} "
                   f"({i['con']})\n\n{i['detalle']}")
    if chequeo["sin_informacion"]:
        st.info("⚪ Sin información de interacciones en el vademécum para: "
                + ", ".join(chequeo["sin_informacion"]) + ". Que no aparezcan interacciones no implica que no existan.")
    hay = bool(chequeo["duplicidades"] or chequeo["interacciones"] or chequeo["avisos"])
    if not hay and not chequeo["sin_informacion"]:
        st.success("✅ Sin duplicidades ni interacciones documentadas con el esquema vigente.")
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
    st.markdown("### 🩺 Esquema del paciente — médico")
    medico = _seleccionar_medico()
    if medico is None:
        return
    paciente = _seleccionar_paciente(medico)
    if paciente is None:
        st.info("Dá de alta un paciente para cargarle un esquema.")
        return
    if st.session_state.get("flash"):
        st.success(st.session_state.pop("flash"))
    tab_esq, tab_ind, tab_cons = st.tabs(["📋 Esquema vigente", "💊 Indicar medicación", "🗓️ Consultas"])
    with tab_esq:
        _tab_esquema(medico, paciente)
    with tab_ind:
        _tab_indicar(medico, paciente)
    with tab_cons:
        _tab_consultas(medico, paciente)


# --------------------------------------------------------------------------- #
# Paciente
# --------------------------------------------------------------------------- #
def render_paciente_view() -> None:
    st.markdown("### 🙋 Mi tratamiento — paciente")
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
        del st.session_state["sesion_paciente"]
        st.rerun()

    with _session() as s:
        esquema = esquema_paciente(s, sesion)
        yo = pac.identificar_paciente(s, sesion.paciente_id)
        ics = ics_paciente(s, yo, yo.id, dias=7)
        resumen = ultimo_resumen_posterior(s, yo, yo.id)

    if resumen is not None:
        with st.container(border=True):
            st.markdown(f"**📋 Lo que te indicó tu médico** ({_fmt(resumen.creado_en, yo.zona_horaria)[:10]})")
            for linea in resumen.contenido.splitlines():
                st.markdown(linea)
            st.caption("Resumen escrito por el asistente a partir de lo que cargó tu médico.")

    st.caption("Tu medicación la indica tu médico. Desde acá no se puede modificar.")
    if not esquema["medicacion_vigente"]:
        st.info("Todavía no tenés medicación cargada.")
    for m in esquema["medicacion_vigente"]:
        with st.container(border=True):
            st.markdown(f"**{m['producto']}** · {' + '.join(m['principios_activos'])}")
            st.markdown(f"{m['dosis']} — {m['pauta']} — comida: {m['con_comida']}"
                        + (f" — hasta {m['hasta'][:10]}" if m["hasta"] else ""))
            if m["indicaciones_del_medico"]:
                st.markdown(f"📝 {m['indicaciones_del_medico']}")
    if esquema["proximas_tomas"]:
        st.markdown("**Próximas tomas**")
        st.table(pd.DataFrame([{"Cuándo": t["cuando"][:16].replace("T", " "), "Medicamento": t["medicamento"]}
                               for t in esquema["proximas_tomas"]]))
    if esquema["proxima_consulta"]:
        st.markdown(f"🗓️ Próxima consulta: **{esquema['proxima_consulta'][:16].replace('T', ' ')}**")
    if "BEGIN:VEVENT" in ics:
        st.download_button("📅 Agregar mis tomas de los próximos 7 días y la consulta a mi calendario (.ics)",
                           data=ics.encode("utf-8"), file_name="medicamentia.ics", mime="text/calendar")
        st.caption("Se abre con Google Calendar, el calendario del celular u Outlook, y te avisa a la hora "
                   "de cada toma. Si cambia tu medicación, volvé a descargarlo.")

    with st.expander("🔎 Contexto que recibe el agente del paciente (JSON)"):
        st.code(json.dumps(esquema, ensure_ascii=False, indent=2), language="json")
    st.info("💬 El chat con el asistente se habilita en el próximo paso.")
