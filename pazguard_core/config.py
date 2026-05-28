"""Configuración centralizada del pazguard-core.

Lee de variables de entorno. Usa dotenv si hay .env en CWD.
"""
import os
from pathlib import Path

try:
    from dotenv import load_dotenv
    # Cargar .env del cwd primero, luego del home del paquete
    for p in (Path.cwd() / '.env', Path(__file__).parent.parent / '.env'):
        if p.exists():
            load_dotenv(p, override=False)
            break
except ImportError:
    pass


DATABASE_URL = (os.environ.get('DATABASE_URL') or os.environ.get('CORE_DATABASE_URL') or '').strip()
"""URL de Postgres. Ej: postgresql://user:pass@host:port/dbname

Acepta `CORE_DATABASE_URL` como fallback para sistemas satélite que separan
la BD del core de su BD propia. Eso evita que el caller tenga que mapear
manualmente la variable antes de importar pazguard_core.
"""

PAZGUARD_CORE_SECRET = os.environ.get('PAZGUARD_CORE_SECRET', '').strip()
"""Secreto para firmar sesiones (itsdangerous). DEBE ser el mismo en todos los sistemas."""

SESSION_COOKIE_NAME = os.environ.get('PAZGUARD_COOKIE_NAME', 'pazguard_session')
"""Nombre de la cookie de sesión cross-sistema."""

SESSION_TTL_HOURS = int(os.environ.get('PAZGUARD_SESSION_TTL_HOURS', '12'))
"""Duración de sesión en horas."""

PIN_INTENTOS_MAX = 5
"""Intentos fallidos antes de bloqueo temporal."""

PIN_BLOQUEO_MINUTOS = 15
"""Minutos de bloqueo tras agotar intentos."""


def validar():
    """Valida que la config mínima esté presente. Raise ValueError si falta algo."""
    faltan = []
    if not DATABASE_URL:
        faltan.append('DATABASE_URL')
    if not PAZGUARD_CORE_SECRET:
        faltan.append('PAZGUARD_CORE_SECRET')
    if faltan:
        raise ValueError(
            f"pazguard-core: faltan variables de entorno: {', '.join(faltan)}. "
            f"Definilas en .env o en el deploy."
        )
