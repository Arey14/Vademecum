from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from sqlmodel import Session, select

from src.treatment import pacientes as pac
from src.treatment import service
from src.treatment.db import get_engine, init_db
from src.treatment.models import Medicacion, Rol, TipoPauta, Vinculo
from src.treatment.permissions import PermisoDenegado
from src.treatment.schemas import MedicacionInput
from src.treatment.service import NoEncontrado, ProductoResuelto, ServicioError

BA = ZoneInfo("America/Argentina/Buenos_Aires")
AHORA = datetime(2026, 11, 10, 8, 0, tzinfo=BA)


def resolver(ref):
    return {"tafirol-1g": ProductoResuelto("TAFIROL 1g", ["Paracetamol"])}[ref]


@pytest.fixture()
def session(tmp_path):
    with Session(init_db(get_engine(tmp_path / "t.db"))) as s:
        yield s


@pytest.fixture()
def medico(session):
    return pac.registrar_medico(session, "Dra. Pérez")


def test_alta_paciente_crea_vinculo_y_devuelve_id(session, medico):
    p = pac.registrar_paciente(session, medico, "  Ana Gómez ")
    assert p.id is not None and p.rol == Rol.PACIENTE and p.nombre == "Ana Gómez"
    assert session.get(Vinculo, (medico.id, p.id)).activo
    assert [x.id for x in pac.pacientes_de(session, medico)] == [p.id]


def test_solo_un_medico_da_de_alta(session, medico):
    p = pac.registrar_paciente(session, medico, "Ana")
    with pytest.raises(PermisoDenegado):
        pac.registrar_paciente(session, p, "Otro")


def test_validaciones_de_alta(session, medico):
    with pytest.raises(ServicioError):
        pac.registrar_paciente(session, medico, "   ")
    with pytest.raises(ServicioError):
        pac.registrar_paciente(session, medico, "Ana", zona_horaria="Marte/Olympus")
    assert pac.pacientes_de(session, medico) == []  # nada quedó a medias


def test_cada_medico_ve_solo_sus_pacientes(session, medico):
    otro = pac.registrar_medico(session, "Dr. López")
    p1 = pac.registrar_paciente(session, medico, "Ana")
    p2 = pac.registrar_paciente(session, otro, "Beto")
    assert [p.id for p in pac.pacientes_de(session, medico)] == [p1.id]
    assert [p.id for p in pac.pacientes_de(session, otro)] == [p2.id]


def test_identificar_paciente(session, medico):
    p = pac.registrar_paciente(session, medico, "Ana")
    assert pac.identificar_paciente(session, p.id).id == p.id
    with pytest.raises(NoEncontrado):
        pac.identificar_paciente(session, 999)
    with pytest.raises(NoEncontrado):  # un médico no es un paciente
        pac.identificar_paciente(session, medico.id)


def test_vincular_paciente_existente(session, medico):
    otro = pac.registrar_medico(session, "Dr. López")
    p = pac.registrar_paciente(session, medico, "Ana")
    pac.vincular_paciente(session, otro, p.id)
    assert [x.id for x in pac.pacientes_de(session, otro)] == [p.id]
    with pytest.raises(NoEncontrado):
        pac.vincular_paciente(session, otro, 999)


def test_consulta_y_medicacion_asociada(session, medico):
    p = pac.registrar_paciente(session, medico, "Ana")
    c = pac.abrir_consulta(session, medico, p.id, "Cefalea", proxima_consulta=AHORA + timedelta(days=30),
                           fecha=AHORA)
    data = MedicacionInput(paciente_id=p.id, producto_ref="tafirol-1g", dosis_cantidad=1,
                           dosis_unidad="comprimido", tipo_pauta=TipoPauta.HORARIOS_FIJOS,
                           horarios_fijos=["08:00", "20:00"], inicio=AHORA, duracion_dias=5)
    med = service.indicar_medicacion(session, medico, data, resolver, consulta_id=c.id, ahora=AHORA)
    assert session.exec(select(Medicacion)).one().consulta_id == c.id == med.consulta_id
    assert [x.id for x in pac.consultas_de(session, medico, p.id)] == [c.id]


def test_consulta_requiere_vinculo_y_fechas_validas(session, medico):
    otro = pac.registrar_medico(session, "Dr. López")
    p = pac.registrar_paciente(session, medico, "Ana")
    with pytest.raises(PermisoDenegado):
        pac.abrir_consulta(session, otro, p.id, "x")
    with pytest.raises(PermisoDenegado):
        pac.consultas_de(session, otro, p.id)
    with pytest.raises(ServicioError):
        pac.abrir_consulta(session, medico, p.id, fecha=AHORA, proxima_consulta=AHORA - timedelta(days=1))
    with pytest.raises(ServicioError):
        pac.abrir_consulta(session, medico, p.id, fecha=datetime(2026, 11, 10, 8, 0))  # sin zona
