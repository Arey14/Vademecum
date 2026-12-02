"""Lectura del esquema vigente y chequeo de un medicamento nuevo contra él.

Lo usa el formulario del médico antes de indicar: muestra duplicidad de principio
activo e interacciones documentadas entre el producto nuevo y lo que el paciente ya
tiene vigente (indicado por el médico o agregado por el paciente).

- Todavía no hay severidad (H-07): se informa "interacción documentada", sin semáforo.
- Si un principio activo no tiene texto de interacciones en el vademécum, se avisa como
  "sin información" en vez de dar a entender que no interactúa (H-09).
"""
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path

from sqlmodel import Session, select

from src.config import GRAPH_DB_PATH
from src.treatment.adherence import clasificar_toma
from src.treatment.models import (
    Alerta,
    EstadoMedicacion,
    EstadoToma,
    EventoPaciente,
    Medicacion,
    Rol,
    TomaProgramada,
    Usuario,
    utcnow,
)
from src.treatment.permissions import PermisoDenegado, medico_vinculado, verificar_ver_paciente
from src.treatment.service import NoEncontrado


def medicacion_vigente(session: Session, actor: Usuario, paciente_id: int) -> list[Medicacion]:
    """Medicación vigente del paciente (de cualquier origen). Lee el paciente o un médico vinculado."""
    verificar_ver_paciente(session, actor, paciente_id)
    return list(session.exec(
        select(Medicacion)
        .where(Medicacion.paciente_id == paciente_id, Medicacion.estado == EstadoMedicacion.VIGENTE)
        .order_by(Medicacion.id)
    ).all())


def _norm(s: str) -> str:
    return (s or "").strip().lower()


def chequear_contra_esquema(
    vigentes: list[Medicacion],
    nuevo_nombre: str,
    nuevos_principios: list[str],
    db_path: str | Path | None = None,
) -> dict:
    """Compara el producto nuevo con la medicación vigente.

    Devuelve `duplicidades`, `interacciones` (con la evidencia de la base),
    `sin_informacion` (principios nuevos sin monografía de interacciones) y `avisos`.
    """
    ruta = Path(db_path) if db_path else GRAPH_DB_PATH
    resultado = {"duplicidades": [], "interacciones": [], "sin_informacion": [], "avisos": []}
    nuevos = [p for p in nuevos_principios if p and p.strip()]
    if not nuevos:
        resultado["avisos"].append(
            f"{nuevo_nombre} no tiene principios activos cargados en el vademécum: "
            "no se pueden verificar duplicidades ni interacciones."
        )
        return resultado

    uri = f"{ruta.resolve().as_uri()}?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as con:
        for p in nuevos:
            fila = con.execute(
                "SELECT interacciones FROM sustancias WHERE LOWER(nombre) = LOWER(?)", (p,)
            ).fetchone()
            if not fila or not (fila[0] or "").strip():
                resultado["sin_informacion"].append(p)

        for med in vigentes:
            existentes = list(med.principios_activos or [])
            for p in nuevos:
                for e in existentes:
                    if _norm(p) == _norm(e):
                        resultado["duplicidades"].append(
                            {"principio_activo": p, "con": med.producto_nombre, "medicacion_id": med.id}
                        )
                        continue
                    fila = con.execute(
                        "SELECT detalle FROM sustancia_interaccion "
                        "WHERE (LOWER(sustancia_origen) = LOWER(?) AND LOWER(sustancia_destino) = LOWER(?)) "
                        "   OR (LOWER(sustancia_origen) = LOWER(?) AND LOWER(sustancia_destino) = LOWER(?))",
                        (p, e, e, p),
                    ).fetchone()
                    if fila:
                        resultado["interacciones"].append({
                            "principio_nuevo": p, "principio_existente": e,
                            "con": med.producto_nombre, "medicacion_id": med.id, "detalle": fila[0],
                        })
    return resultado


def productos_con_principio(sustancia: str, limite: int = 50,
                            db_path: str | Path | None = None) -> list[dict]:
    """Productos del vademécum que contienen ese principio activo (para elegir una marca
    cuando el médico escribe la sustancia). Primero los monodroga, luego por nombre."""
    ruta = Path(db_path) if db_path else GRAPH_DB_PATH
    uri = f"{ruta.resolve().as_uri()}?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as con:
        filas = con.execute(
            "SELECT p.producto_ref, p.nombre_producto, p.laboratorio_nombre, "
            "       (SELECT GROUP_CONCAT(ps2.sustancia_name, ' + ') FROM producto_sustancia ps2 "
            "         WHERE ps2.producto_ref = p.producto_ref) AS principios, "
            "       (SELECT COUNT(*) FROM producto_sustancia ps3 WHERE ps3.producto_ref = p.producto_ref) AS n "
            "FROM productos p JOIN producto_sustancia ps ON ps.producto_ref = p.producto_ref "
            "WHERE LOWER(ps.sustancia_name) = LOWER(?) "
            "ORDER BY n, p.nombre_producto LIMIT ?",
            (sustancia, limite),
        ).fetchall()
    return [
        {"producto_ref": r[0], "nombre": r[1], "laboratorio": r[2],
         "principios_activos": r[3].split(" + ") if r[3] else []}
        for r in filas
    ]


def tomas_agenda(
    session: Session,
    actor: Usuario,
    paciente_id: int,
    ahora: datetime | None = None,
    horas_atras: int = 24,
    dias_adelante: int = 2,
) -> list[dict]:
    """Tomas programadas del paciente en la ventana [ahora - horas_atras, ahora + dias_adelante].

    Solo lectura, con verificación de permisos (el paciente o un médico vinculado).
    """
    verificar_ver_paciente(session, actor, paciente_id)
    ahora = ahora or utcnow()
    desde = ahora - timedelta(hours=horas_atras)
    hasta = ahora + timedelta(days=dias_adelante)
    meds = {
        m.id: m
        for m in session.exec(select(Medicacion).where(Medicacion.paciente_id == paciente_id)).all()
    }
    if not meds:
        return []
    tomas = session.exec(
        select(TomaProgramada)
        .where(
            TomaProgramada.medicacion_id.in_(list(meds)),
            TomaProgramada.fecha_hora_prevista >= desde,
            TomaProgramada.fecha_hora_prevista <= hasta,
        )
        .order_by(TomaProgramada.fecha_hora_prevista, TomaProgramada.id)
    ).all()
    salida = []
    for t in tomas:
        med = meds[t.medicacion_id]
        salida.append({
            "id": t.id,
            "medicacion_id": t.medicacion_id,
            "producto": med.producto_nombre,
            "dosis": f"{med.dosis_cantidad:g} {med.dosis_unidad}",
            "con_comida": med.con_comida.value,
            "prevista": t.fecha_hora_prevista,
            "estado": t.estado,
            "clase": clasificar_toma(t, ahora),
            "fecha_hora_real": t.fecha_hora_real,
        })
    return salida


def eventos_recientes(
    session: Session,
    actor: Usuario,
    paciente_id: int,
    limite: int = 20,
) -> list[EventoPaciente]:
    """Últimos eventos reportados por el paciente (más recientes primero)."""
    verificar_ver_paciente(session, actor, paciente_id)
    return list(session.exec(
        select(EventoPaciente)
        .where(EventoPaciente.paciente_id == paciente_id)
        .order_by(EventoPaciente.fecha_evento.desc(), EventoPaciente.id.desc())
        .limit(limite)
    ).all())


def marcar_alerta_vista(
    session: Session,
    actor: Usuario,
    alerta_id: int,
    ahora: datetime | None = None,
) -> Alerta:
    """Marca una alerta como revisada por un médico vinculado al paciente."""
    if actor.rol != Rol.MEDICO:
        raise PermisoDenegado("Solo un médico puede marcar alertas como vistas.")
    alerta = session.get(Alerta, alerta_id)
    if alerta is None:
        raise NoEncontrado(f"No existe la alerta {alerta_id}.")
    if not medico_vinculado(session, actor.id, alerta.paciente_id):
        raise PermisoDenegado("El médico no está vinculado a este paciente.")
    alerta.visto_por_medico = True
    alerta.fecha_visto = ahora or utcnow()
    session.add(alerta)
    session.commit()
    session.refresh(alerta)
    return alerta
