"""E7: informe de validez y diversidad de la cohorte sintética.

    python -m src.evaluacion.cohorte [--cohorte data/synthetic]
"""
import argparse

from src.evaluacion.comun import AHORA, COHORTE, guardar, imprimir, sesiones
from src.synthetic.catalogo import Catalogo
from src.synthetic.validacion import validar_cohorte


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--cohorte", default=str(COHORTE))
    a = ap.parse_args()
    with sesiones(a.cohorte) as (s, gt):
        informe = validar_cohorte(s, gt, Catalogo(), AHORA)
    imprimir("Cohorte sintética", informe)
    print(f"\nInforme: {guardar('cohorte', informe)}")
    if not informe["ok"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
