from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
from sqlmodel import Session

from src.config import GRAPH_DB_PATH
from src.treatment import pacientes as pac
from src.treatment import service
from src.treatment.db import get_engine, init_db
from src.treatment.esquema import chequear_contra_esquema, medicacion_vigente, productos_con_principio
from src.treatment.models import Medicacion, TipoPauta
from src.treatment.permissions import PermisoDenegado
from src.treatment.schemas import MedicacionInput
from src.treatment.service import ProductoResuelto

BA = ZoneInfo("America/Argentina/Buenos_Aires")
AHORA = datetime(2026, 11, 10, 8, 0, tzinfo=BA)
requiere_grafo = pytest.mark.skipif(not GRAPH_DB_PATH.exists(), reason="no está la base del grafo")


def _med(nombre, principios, id_=1):
    return Medicacion(id=id_, paciente_id=1, creado_por_id=1, origen="medico", producto_ref="x",
                      producto_nombre=nombre, principios_activos=principios, dosis_cantidad=1,
                      dosis_unidad="comprimido", tipo_pauta=TipoPauta.HORARIOS_FIJOS, inicio=AHORA)


@requiere_grafo
def test_interaccion_documentada():
    r = chequear_contra_esquema([_med("SINTROM", ["Acenocumarol"])], "IBUPIRAC", ["Ibuprofeno"])
    assert len(r["interacciones"]) == 1
    i = r["interacciones"][0]
    assert (i["principio_nuevo"], i["principio_existente"], i["con"]) == ("Ibuprofeno", "Acenocumarol", "SINTROM")
    assert i["detalle"]
    assert r["duplicidades"] == []


@requiere_grafo
def test_duplicidad_sin_distinguir_mayusculas():
    r = chequear_contra_esquema([_med("TAFIROL 1g", ["Paracetamol"])], "PARACETAMOL TEVA", ["PARACETAMOL "])
    assert [d["principio_activo"] for d in r["duplicidades"]] == ["PARACETAMOL "]
    assert r["interacciones"] == []


@requiere_grafo
def test_sin_principio_activo_y_sin_informacion():
    r = chequear_contra_esquema([], "PRODUCTO X", [])
    assert r["avisos"] and not r["interacciones"]
    r = chequear_contra_esquema([], "ACANTO", ["Acanto"])  # sustancia sin texto de interacciones
    assert r["sin_informacion"] == ["Acanto"]


@requiere_grafo
def test_productos_con_principio_monodroga_primero():
    prods = productos_con_principio("Paracetamol", limite=200)
    assert prods and all(p["producto_ref"].startswith("pv-") for p in prods)
    largos = [len(p["principios_activos"]) for p in prods]
    assert largos == sorted(largos) and largos[0] == 1
    assert productos_con_principio("NoExisteEstaDroga") == []


def test_medicacion_vigente_respeta_permisos(tmp_path):
    with Session(init_db(get_engine(tmp_path / "t.db"))) as s:
        medico = pac.registrar_medico(s, "Dra. Pérez")
        otro = pac.registrar_medico(s, "Dr. López")
        p = pac.registrar_paciente(s, medico, "Ana")
        data = MedicacionInput(paciente_id=p.id, producto_ref="t", dosis_cantidad=1, dosis_unidad="comprimido",
                               tipo_pauta=TipoPauta.CADA_N_HORAS, cada_n_horas=8, inicio=AHORA)
        service.indicar_medicacion(s, medico, data, lambda _: ProductoResuelto("TAFIROL", ["Paracetamol"]),
                                   ahora=AHORA)
        assert [m.producto_nombre for m in medicacion_vigente(s, medico, p.id)] == ["TAFIROL"]
        assert len(medicacion_vigente(s, p, p.id)) == 1
        with pytest.raises(PermisoDenegado):
            medicacion_vigente(s, otro, p.id)
