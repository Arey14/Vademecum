"""Generar los resúmenes desde la terminal (para probar y para la demo, mientras no estén en la UI).

    python -m src.seguimiento previo <medico_id> <paciente_id>      # C3: para el médico
    python -m src.seguimiento posterior <medico_id> <consulta_id>   # C4: para el paciente

Usa el modelo del .env (LLM_MODO) y la base de tratamiento (por defecto data/treatment.db).
El resumen queda guardado en la tabla `resumen`; el posterior lo ve el paciente en su vista.
"""
import argparse
import sys

from sqlmodel import Session

from src.llm.cliente import crear_cliente
from src.seguimiento.resumen import generar_resumen_previo
from src.seguimiento.resumen_posterior import generar_resumen_posterior
from src.treatment.db import get_engine, init_db
from src.treatment.models import Rol, Usuario


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Genera el resumen previo (médico) o posterior (paciente).")
    ap.add_argument("tipo", choices=("previo", "posterior"))
    ap.add_argument("medico_id", type=int)
    ap.add_argument("id", type=int, help="paciente_id (previo) o consulta_id (posterior)")
    ap.add_argument("--db", default=None, help="Base de tratamiento (por defecto data/treatment.db)")
    a = ap.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")

    engine = init_db(get_engine(a.db))
    cliente = crear_cliente(engine)
    with Session(engine) as s:
        medico = s.get(Usuario, a.medico_id)
        if medico is None or medico.rol != Rol.MEDICO:
            raise SystemExit(f"No hay un médico con id {a.medico_id}.")
        if a.tipo == "previo":
            resumen, _ = generar_resumen_previo(s, cliente, medico, a.id)
        else:
            resumen, _ = generar_resumen_posterior(s, cliente, medico, a.id)
        print(resumen.contenido)
        print(f"\n[resumen:{resumen.id} · hechos: {', '.join(resumen.hechos_fuente) or '—'} · "
              f"modelo: {cliente.principal.nombre}:{cliente.principal.modelo}]")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
