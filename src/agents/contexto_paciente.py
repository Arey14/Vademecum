"""Contexto del agente del paciente: qué medicación tiene en su esquema.

El paciente se identifica con su ID al abrir el chat (`abrir_sesion_paciente`). A partir
de ahí la sesión queda **atada a ese paciente**: las tools del agente reciben la sesión,
no un `paciente_id`, así el LLM no puede pedir los datos de otra persona aunque se lo
pidan en el chat (D-19). Todo es de solo lectura: el paciente no edita su esquema.

`esquema_paciente` devuelve un diccionario JSON-serializable, armado por código a partir
de `snapshots.estado_paciente` (el LLM no ve las tablas, MODELO_DATOS §6), con solo lo que
el agente del paciente necesita: la medicación vigente con su pauta e indicaciones, las
próximas tomas, las tomas sin registrar y la próxima consulta.

Uso:
    sesion = abrir_sesion_paciente(session, paciente_id=3)
    esquema = esquema_paciente(session, sesion)

CLI (para inspeccionar lo que vería el agente):
    python -m src.agents.contexto_paciente 3
"""
import argparse
import json
import sys
from dataclasses import dataclass
from datetime import datetime

from sqlmodel import Session

from src.treatment.db import get_engine, init_db
from src.treatment.pacientes import identificar_paciente
from src.treatment.snapshots import estado_paciente


@dataclass(frozen=True)
class SesionPaciente:
    """Sesión de chat de un paciente. Se crea solo con `abrir_sesion_paciente`."""

    paciente_id: int
    nombre: str
    zona_horaria: str


def abrir_sesion_paciente(session: Session, paciente_id: int) -> SesionPaciente:
    """Identifica al paciente por su ID (`NoEncontrado` si no existe o no es paciente)."""
    p = identificar_paciente(session, paciente_id)
    return SesionPaciente(paciente_id=p.id, nombre=p.nombre, zona_horaria=p.zona_horaria)


def esquema_paciente(session: Session, sesion: SesionPaciente, ahora: datetime | None = None,
                     max_proximas: int = 5) -> dict:
    """Esquema vigente del paciente de la sesión, listo para pasarle al agente."""
    actor = identificar_paciente(session, sesion.paciente_id)  # el actor es el propio paciente
    estado = estado_paciente(session, actor, actor.id, ahora=ahora, max_proximas=max_proximas)
    medicacion = [
        {
            "id": m["id"],
            "producto": m["producto"],
            "producto_ref": m["producto_ref"],
            "principios_activos": m["principios_activos"],
            "dosis": m["dosis"],
            "pauta": m["pauta"],
            "con_comida": m["con_comida"],
            "indicaciones_del_medico": m["indicaciones"],
            "hasta": m["hasta"],
            "indicada_por": "médico" if m["origen"] == "medico" else "el paciente (por su cuenta)",
        }
        for m in estado["medicacion_vigente"]
    ]
    return {
        "paciente": estado["paciente"],
        "ahora": estado["ahora"],
        "medicacion_vigente": medicacion,
        "proximas_tomas": estado["proximas_tomas"],
        "tomas_sin_registrar_24h": estado["tomas_sin_registrar_24h"],
        "proxima_consulta": estado["proxima_consulta"],
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Muestra el esquema que vería el agente del paciente.")
    ap.add_argument("paciente_id", type=int)
    ap.add_argument("--db", default=None, help="Base de tratamiento (por defecto data/treatment.db)")
    args = ap.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")
    with Session(init_db(get_engine(args.db))) as s:
        sesion = abrir_sesion_paciente(s, args.paciente_id)
        print(json.dumps(esquema_paciente(s, sesion), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
