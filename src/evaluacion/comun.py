"""Lo compartido por los scripts de evaluación: rutas, sesiones, split e informes."""
import json
import sys
import unicodedata
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from sqlmodel import Session, select

from src.synthetic.generador import FECHA_REFERENCIA
from src.synthetic.gt import GtPaciente, get_gt_engine
from src.treatment.db import get_engine
from src.treatment.models import Rol, Usuario

COHORTE = Path("data/synthetic")
SALIDA = Path("data/eval")
SPLITS = ("dev", "test")
AHORA = FECHA_REFERENCIA


@contextmanager
def sesiones(cohorte: str | Path = COHORTE):
    """(session del tratamiento, session de la verdad) sobre una cohorte ya generada."""
    cohorte = Path(cohorte)
    rutas = cohorte / "treatment_sint.db", cohorte / "gt_sint.db"
    for r in rutas:
        if not r.exists():
            raise SystemExit(f"No existe {r}. Generá la cohorte con: make cohorte")
    engine, gt_engine = get_engine(rutas[0]), get_gt_engine(rutas[1])
    with Session(engine) as s, Session(gt_engine) as gt:
        yield s, gt
    engine.dispose()
    gt_engine.dispose()


def pacientes_del_split(gt: Session, split: str) -> list[GtPaciente]:
    if split not in SPLITS:
        raise SystemExit(f"split inválido: {split}")
    if split == "test":
        print("ATENCION: corriendo sobre el split TEST (solo para la evaluación final, E6).", file=sys.stderr)
    return gt.exec(select(GtPaciente).where(GtPaciente.split == split).order_by(GtPaciente.indice)).all()


def medico_de_la_cohorte(session: Session) -> Usuario:
    return session.exec(select(Usuario).where(Usuario.rol == Rol.MEDICO).order_by(Usuario.id)).first()


def plano(s: str | None) -> str:
    """Minúsculas, sin tildes ni espacios de más (para comparar nombres)."""
    s = unicodedata.normalize("NFD", (s or "").lower())
    return " ".join("".join(c for c in s if unicodedata.category(c) != "Mn").split())


def prf(tp: int, fp: int, fn: int) -> dict:
    p = tp / (tp + fp) if tp + fp else 0.0
    r = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * p * r / (p + r) if p + r else 0.0
    return {"precision": round(p, 3), "recall": round(r, 3), "f1": round(f1, 3), "soporte": tp + fn}


def proporcion(n: int, d: int) -> float | None:
    return round(n / d, 3) if d else None


def guardar(nombre: str, informe: dict, salida: str | Path = SALIDA) -> Path:
    salida = Path(salida)
    salida.mkdir(parents=True, exist_ok=True)
    ruta = salida / f"{nombre}_{datetime.now():%Y%m%d_%H%M%S}.json"
    ruta.write_text(json.dumps(informe, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    return ruta


def imprimir(titulo: str, datos: dict) -> None:
    print(f"\n== {titulo} ==")
    print(json.dumps(datos, ensure_ascii=False, indent=2, default=str))
