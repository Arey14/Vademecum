"""Exportación a calendario (.ics) de las tomas y de la próxima consulta (M4, tarea C5).

El paciente descarga un archivo que abre cualquier calendario (Google, Apple, Outlook) y le
avisa a la hora de cada toma. Se genera por código, sin LLM y sin dependencias nuevas
(iCalendar, RFC 5545).

- Una toma por evento, solo las **pendientes** dentro de los próximos `dias` días (por
  defecto 7). Las tomas a demanda no tienen horario, así que no van.
- La próxima consulta, con un aviso el día anterior.
- Cada evento tiene un UID estable (`toma-<id>@medicamentia`): si el paciente vuelve a
  importar el archivo, el calendario actualiza los eventos en vez de duplicarlos.
- Los recordatorios no los crea el agente: se exportan desde el esquema que cargó el
  médico (P-14 y la tarea C5 de PENDIENTES_MVP.md).

CLI:
    python -m src.treatment.calendario <paciente_id> [--dias 7] [--db ...] [-o tomas.ics]
"""
import argparse
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlmodel import Session, select

from src.treatment.models import Consulta, EstadoToma, Medicacion, TomaProgramada, Usuario, utcnow
from src.treatment.permissions import verificar_ver_paciente

PRODID = "-//MedicamentIA//Tomas y consultas//ES"
DURACION_TOMA = timedelta(minutes=15)


def _escapar(texto: str) -> str:
    return (texto or "").replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def _utc(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _plegar(linea: str) -> str:
    """Líneas de hasta 75 octetos; las siguientes empiezan con un espacio (RFC 5545 §3.1)."""
    datos = linea.encode("utf-8")
    if len(datos) <= 75:
        return linea
    partes, actual = [], b""
    for c in linea:
        b = c.encode("utf-8")
        if len(actual) + len(b) > (75 if not partes else 74):
            partes.append(actual.decode("utf-8"))
            actual = b""
        actual += b
    partes.append(actual.decode("utf-8"))
    return "\r\n ".join(partes)


def _evento(uid: str, inicio: datetime, fin: datetime, titulo: str, descripcion: str, aviso: str,
            sello: datetime) -> list[str]:
    return [
        "BEGIN:VEVENT",
        f"UID:{uid}",
        f"DTSTAMP:{_utc(sello)}",
        f"DTSTART:{_utc(inicio)}",
        f"DTEND:{_utc(fin)}",
        f"SUMMARY:{_escapar(titulo)}",
        f"DESCRIPTION:{_escapar(descripcion)}",
        "BEGIN:VALARM",
        "ACTION:DISPLAY",
        f"DESCRIPTION:{_escapar(titulo)}",
        f"TRIGGER:{aviso}",
        "END:VALARM",
        "END:VEVENT",
    ]


def ics_paciente(session: Session, actor: Usuario, paciente_id: int, dias: int = 7,
                 ahora: datetime | None = None) -> str:
    """El calendario del paciente como texto .ics (lo puede pedir él o un médico vinculado)."""
    verificar_ver_paciente(session, actor, paciente_id)
    ahora = ahora or utcnow()
    hasta = ahora + timedelta(days=dias)
    paciente = session.get(Usuario, paciente_id)

    meds = {m.id: m for m in session.exec(select(Medicacion).where(Medicacion.paciente_id == paciente_id)).all()}
    tomas = session.exec(
        select(TomaProgramada).where(
            TomaProgramada.medicacion_id.in_(list(meds) or [-1]),
            TomaProgramada.estado == EstadoToma.PENDIENTE,
            TomaProgramada.fecha_hora_prevista >= ahora,
            TomaProgramada.fecha_hora_prevista < hasta,
        ).order_by(TomaProgramada.fecha_hora_prevista)
    ).all()

    lineas = ["BEGIN:VCALENDAR", "VERSION:2.0", f"PRODID:{PRODID}", "CALSCALE:GREGORIAN", "METHOD:PUBLISH",
              f"X-WR-CALNAME:{_escapar('MedicamentIA · ' + paciente.nombre)}"]
    for t in tomas:
        m = meds[t.medicacion_id]
        titulo = f"Tomar {m.producto_nombre} ({m.dosis_cantidad:g} {m.dosis_unidad})"
        descripcion = "Indicado por tu médico."
        if m.indicaciones_medico:
            descripcion += f" {m.indicaciones_medico}"
        if m.con_comida.value in ("con", "sin"):
            descripcion += " Con comida." if m.con_comida.value == "con" else " Sin comida (en ayunas)."
        descripcion += " Después registrá la toma en MedicamentIA."
        lineas += _evento(f"toma-{t.id}@medicamentia", t.fecha_hora_prevista, t.fecha_hora_prevista + DURACION_TOMA,
                          titulo, descripcion, "PT0M", ahora)

    consulta = session.exec(
        select(Consulta).where(Consulta.paciente_id == paciente_id, Consulta.proxima_consulta.is_not(None))
        .order_by(Consulta.fecha.desc(), Consulta.id.desc())
    ).first()
    if consulta and consulta.proxima_consulta and consulta.proxima_consulta >= ahora:
        p = consulta.proxima_consulta
        lineas += _evento(f"consulta-{consulta.id}@medicamentia", p, p + timedelta(minutes=30),
                          "Consulta médica", "Próxima consulta de control (MedicamentIA).", "-P1D", ahora)
    lineas.append("END:VCALENDAR")
    return "\r\n".join(_plegar(x) for x in lineas) + "\r\n"


def main(argv: list[str] | None = None) -> int:
    from src.treatment.db import get_engine, init_db
    from src.treatment.pacientes import identificar_paciente

    ap = argparse.ArgumentParser(description="Exporta las tomas y la próxima consulta a un .ics.")
    ap.add_argument("paciente_id", type=int)
    ap.add_argument("--dias", type=int, default=7)
    ap.add_argument("--db", default=None, help="Base de tratamiento (por defecto data/treatment.db)")
    ap.add_argument("-o", "--salida", default=None, help="Archivo .ics (por defecto, a la pantalla)")
    a = ap.parse_args(argv)
    with Session(init_db(get_engine(a.db))) as s:
        paciente = identificar_paciente(s, a.paciente_id)
        texto = ics_paciente(s, paciente, paciente.id, dias=a.dias)
    if a.salida:
        Path(a.salida).write_text(texto, encoding="utf-8", newline="")
        print(f"{texto.count('BEGIN:VEVENT')} eventos en {a.salida}")
    else:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stdout.write(texto)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
