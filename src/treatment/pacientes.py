"""Alta de médicos y pacientes, consultas e identificación del paciente por ID.

Es la puerta de entrada del formulario del médico: el médico da de alta al paciente
(queda vinculado a él), abre una consulta y le indica medicación con
`service.indicar_medicacion`. El paciente se identifica después con su ID
(`Usuario.id`) para acceder a su esquema desde el chat.

Permisos (en el código, no en el prompt):
- Solo un médico da de alta pacientes; el alta crea el `Vinculo` médico ↔ paciente.
- Solo un médico vinculado abre consultas de ese paciente.
- Un médico solo lista a sus pacientes.

Límite conocido: el ID es un identificador, no una credencial. La autenticación
real (login, código de acceso) queda fuera del MVP.
"""
from datetime import datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlmodel import Session, select

from src.treatment.models import Consulta, Rol, Usuario, Vinculo, utcnow
from src.treatment.permissions import PermisoDenegado, medico_vinculado
from src.treatment.schedule import DEFAULT_TZ
from src.treatment.service import NoEncontrado, ServicioError, _atomico


def _validar_nombre(nombre: str) -> str:
    nombre = (nombre or "").strip()
    if not nombre:
        raise ServicioError("El nombre no puede estar vacío.")
    return nombre


def _validar_zona(zona: str) -> str:
    try:
        ZoneInfo(zona)
    except (ZoneInfoNotFoundError, ValueError) as e:
        raise ServicioError(f"Zona horaria inválida: {zona!r}.") from e
    return zona


def _exigir_medico(actor: Usuario) -> None:
    if actor.rol != Rol.MEDICO:
        raise PermisoDenegado("Solo un médico puede realizar esta operación.")


@_atomico
def registrar_medico(session: Session, nombre: str, zona_horaria: str = DEFAULT_TZ) -> Usuario:
    medico = Usuario(rol=Rol.MEDICO, nombre=_validar_nombre(nombre),
                     zona_horaria=_validar_zona(zona_horaria))
    session.add(medico)
    return medico


@_atomico
def registrar_paciente(
    session: Session,
    medico: Usuario,
    nombre: str,
    zona_horaria: str = DEFAULT_TZ,
    es_sintetico: bool = False,
) -> Usuario:
    """El médico da de alta a un paciente; queda vinculado a ese médico. Devuelve el
    paciente: su `id` es el identificador con el que accede al chat."""
    _exigir_medico(medico)
    paciente = Usuario(rol=Rol.PACIENTE, nombre=_validar_nombre(nombre),
                       zona_horaria=_validar_zona(zona_horaria), es_sintetico=es_sintetico)
    session.add(paciente)
    session.flush()
    session.add(Vinculo(medico_id=medico.id, paciente_id=paciente.id))
    return paciente


@_atomico
def vincular_paciente(session: Session, medico: Usuario, paciente_id: int) -> Vinculo:
    """Vincula un paciente existente a otro médico (relación n:m, D-12)."""
    _exigir_medico(medico)
    identificar_paciente(session, paciente_id)
    v = session.get(Vinculo, (medico.id, paciente_id))
    if v is None:
        v = Vinculo(medico_id=medico.id, paciente_id=paciente_id)
        session.add(v)
    v.activo = True
    return v


def pacientes_de(session: Session, medico: Usuario) -> list[Usuario]:
    """Pacientes con vínculo activo con el médico, ordenados por id."""
    _exigir_medico(medico)
    return list(session.exec(
        select(Usuario)
        .join(Vinculo, Vinculo.paciente_id == Usuario.id)
        .where(Vinculo.medico_id == medico.id, Vinculo.activo == True)  # noqa: E712
        .order_by(Usuario.id)
    ).all())


def medicos(session: Session) -> list[Usuario]:
    return list(session.exec(select(Usuario).where(Usuario.rol == Rol.MEDICO).order_by(Usuario.id)).all())


def identificar_paciente(session: Session, paciente_id: int) -> Usuario:
    """Devuelve el paciente con ese ID, o `NoEncontrado` si no existe o no es paciente."""
    paciente = session.get(Usuario, paciente_id)
    if paciente is None or paciente.rol != Rol.PACIENTE:
        raise NoEncontrado(f"No existe un paciente con ID {paciente_id}.")
    return paciente


@_atomico
def abrir_consulta(
    session: Session,
    medico: Usuario,
    paciente_id: int,
    diagnostico: str | None = None,
    notas: str | None = None,
    proxima_consulta: datetime | None = None,
    fecha: datetime | None = None,
) -> Consulta:
    """Registra una consulta; la medicación indicada en ella lleva su `consulta_id`."""
    _exigir_medico(medico)
    identificar_paciente(session, paciente_id)
    if not medico_vinculado(session, medico.id, paciente_id):
        raise PermisoDenegado("El médico no está vinculado a este paciente.")
    fecha = fecha or utcnow()
    for dt, campo in ((fecha, "fecha"), (proxima_consulta, "proxima_consulta")):
        if dt is not None and dt.tzinfo is None:
            raise ServicioError(f"`{campo}` debe incluir zona horaria.")
    if proxima_consulta is not None and proxima_consulta <= fecha:
        raise ServicioError("La próxima consulta tiene que ser posterior a la consulta.")
    consulta = Consulta(
        paciente_id=paciente_id, medico_id=medico.id, fecha=fecha,
        diagnostico=(diagnostico or "").strip() or None, notas=(notas or "").strip() or None,
        proxima_consulta=proxima_consulta,
    )
    session.add(consulta)
    return consulta


def consultas_de(session: Session, medico: Usuario, paciente_id: int) -> list[Consulta]:
    """Consultas del paciente (más reciente primero), visibles para un médico vinculado."""
    _exigir_medico(medico)
    if not medico_vinculado(session, medico.id, paciente_id):
        raise PermisoDenegado("El médico no está vinculado a este paciente.")
    return list(session.exec(
        select(Consulta).where(Consulta.paciente_id == paciente_id)
        .order_by(Consulta.fecha.desc(), Consulta.id.desc())
    ).all())
