"""Configuración del proveedor de LLM por variables de entorno (decisión D-27).

Modos (`LLM_MODO`):
    simulado   cliente falso con respuestas guionadas; no se conecta a nada (default)
    local      llama.cpp (`llama-server`) en la PC con la RTX 3090, API compatible con OpenAI
    groq       Groq (plan gratis), mismo modelo open source, como respaldo

El respaldo (`LLM_RESPALDO`, opcional) se usa solo si el principal no responde (conexión,
timeout, 429 o 5xx). Sus variables llevan el prefijo `LLM_RESPALDO_` (ej. `LLM_RESPALDO_MODELO`).

Si existe un archivo `.env` en la raíz del repo, se cargan sus variables (sin pisar las que
ya están definidas en el entorno). Ver `.env.example` y docs/LLM.md.
"""
import os
from dataclasses import dataclass
from pathlib import Path

from src.config import PROJECT_ROOT

SIMULADO = "simulado"
LOCAL = "local"
GROQ = "groq"
MODOS = (SIMULADO, LOCAL, GROQ)

# Valores por defecto de cada proveedor. El costo por token es 0: llama.cpp es local y
# Groq se usa en su plan gratis. En local se puede estimar la energía (watts y USD/kWh).
PRESETS: dict[str, dict] = {
    LOCAL: {"base_url": "http://localhost:8080/v1", "modelo": "gpt-oss-20b"},
    GROQ: {"base_url": "https://api.groq.com/openai/v1", "modelo": "openai/gpt-oss-20b"},
}


class ErrorConfiguracion(Exception):
    pass


@dataclass(frozen=True)
class ConfigProveedor:
    nombre: str                    # "local" | "groq"
    base_url: str
    modelo: str
    api_key: str | None = None
    timeout_s: float = 120.0
    usd_por_mtok_entrada: float = 0.0
    usd_por_mtok_salida: float = 0.0
    watts: float = 0.0             # consumo estimado de la máquina mientras infiere (solo local)
    usd_por_kwh: float = 0.0

    def costo(self, tokens_in: int, tokens_out: int, latencia_ms: int) -> float:
        """USD de una llamada: tokens × precio + energía (watts × tiempo × tarifa)."""
        por_tokens = (tokens_in * self.usd_por_mtok_entrada + tokens_out * self.usd_por_mtok_salida) / 1e6
        energia = self.watts / 1000 * (latencia_ms / 3_600_000) * self.usd_por_kwh
        return por_tokens + energia


def cargar_dotenv(ruta: Path | None = None) -> None:
    """Carga `KEY=valor` de un .env sin pisar el entorno. Ignora comentarios y líneas vacías."""
    ruta = ruta or PROJECT_ROOT / ".env"
    if not ruta.exists():
        return
    for linea in ruta.read_text(encoding="utf-8").splitlines():
        linea = linea.strip()
        if not linea or linea.startswith("#") or "=" not in linea:
            continue
        clave, valor = linea.split("=", 1)
        os.environ.setdefault(clave.strip(), valor.strip().strip('"').strip("'"))


def _float(env: dict, clave: str, default: float = 0.0) -> float:
    valor = env.get(clave)
    if valor in (None, ""):
        return default
    try:
        return float(valor)
    except ValueError as e:
        raise ErrorConfiguracion(f"{clave} tiene que ser un número (vale {valor!r}).") from e


def config_proveedor(modo: str, env: dict | None = None, prefijo: str = "LLM_") -> ConfigProveedor:
    """Arma la configuración de `modo` ("local" o "groq") con las variables `<prefijo>*`."""
    env = os.environ if env is None else env
    if modo not in PRESETS:
        raise ErrorConfiguracion(f"Proveedor {modo!r} inválido. Opciones: {', '.join(PRESETS)}.")
    preset = PRESETS[modo]
    api_key = env.get(f"{prefijo}API_KEY") or (env.get("GROQ_API_KEY") if modo == GROQ else None)
    if modo == GROQ and not api_key:
        raise ErrorConfiguracion(f"Falta la API key de Groq ({prefijo}API_KEY o GROQ_API_KEY).")
    return ConfigProveedor(
        nombre=modo,
        base_url=(env.get(f"{prefijo}BASE_URL") or preset["base_url"]).rstrip("/"),
        modelo=env.get(f"{prefijo}MODELO") or preset["modelo"],
        api_key=api_key or None,
        timeout_s=_float(env, f"{prefijo}TIMEOUT_S", 120.0),
        usd_por_mtok_entrada=_float(env, f"{prefijo}USD_MTOK_ENTRADA"),
        usd_por_mtok_salida=_float(env, f"{prefijo}USD_MTOK_SALIDA"),
        watts=_float(env, f"{prefijo}WATTS"),
        usd_por_kwh=_float(env, f"{prefijo}USD_KWH"),
    )
