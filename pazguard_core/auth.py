"""Módulo de autenticación centralizada para la suite PAZGUARD.

Expone:
- hash_pin(pin) → str
- login(username, pin, ip=None, user_agent=None) → dict user | None
- create_session(usuario_id, sistema) → token str
- validate_session(token) → dict session | None
- logout(token)
- logout_all(usuario_id) → int (sesiones cerradas)
- signed_token(payload) / verify_signed(token)   (para compatibilidad con itsdangerous)
"""
import hashlib
import logging
import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional

from itsdangerous import URLSafeTimedSerializer, BadSignature, SignatureExpired

from pazguard_core import config
from pazguard_core.db import get_conn

logger = logging.getLogger(__name__)

_serializer: Optional[URLSafeTimedSerializer] = None


def _get_serializer() -> URLSafeTimedSerializer:
    global _serializer
    if _serializer is None:
        config.validar()
        _serializer = URLSafeTimedSerializer(config.PAZGUARD_CORE_SECRET, salt='pazguard-core-v1')
    return _serializer


def hash_pin(pin: str) -> str:
    """SHA-256 de un PIN. Mismo algoritmo que todos los sistemas actuales."""
    return hashlib.sha256((pin or '').encode('utf-8')).hexdigest()


def _row_to_user(row: dict) -> dict:
    """Serializa una fila de usuarios_global al formato estándar."""
    return {
        'id': row['id'],
        'username': row['username'],
        'nombre_completo': row.get('nombre_completo'),
        'email': row.get('email'),
        'telegram_id': row.get('telegram_id'),
        'rol_global': row.get('rol_global', 'usuario'),
        'activo': bool(row.get('activo', True)),
    }


_DUMMY_HASH = hashlib.sha256(b'__nonexistent_user_dummy_pin_hash__').hexdigest()

def login(username: str, pin: str, ip: Optional[str] = None, user_agent: Optional[str] = None) -> Optional[dict]:
    """Valida credenciales. Retorna dict del usuario o None.

    Maneja bloqueo tras config.PIN_INTENTOS_MAX fallos consecutivos.

    FIX audit pasada 1 CRITICO #4 (timing attack): siempre ejecutar
    hash_pin (incluso si user no existe) y comparar con hmac.compare_digest
    (constant-time). Antes:
      - return None inmediato si user no existe -> latencia menor -> enum
      - != comparacion short-circuit -> timing leak primer byte distinto
    """
    import hmac
    if not username or not pin:
        return None
    now = datetime.now(timezone.utc)
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM usuarios_global WHERE lower(username) = lower(%s)",
            (username.strip(),)
        ).fetchone()

        # FIX C4: NUNCA return None inmediato. Calcular hash siempre y
        # comparar contra dummy si user no existe -> latencia constante.
        target_hash = row['pin_hash'] if row else _DUMMY_HASH
        provided_hash = hash_pin(pin)
        hash_match = hmac.compare_digest(target_hash, provided_hash)

        if not row:
            return None
        if not row.get('activo'):
            return None
        if row.get('bloqueado_hasta') and row['bloqueado_hasta'] > now:
            return None

        if not hash_match:
            # Incrementar intentos fallidos
            intentos = int(row.get('intentos_fallidos') or 0) + 1
            bloqueo = None
            if intentos >= config.PIN_INTENTOS_MAX:
                bloqueo = now + timedelta(minutes=config.PIN_BLOQUEO_MINUTOS)
                intentos = 0  # reset tras bloquear
            conn.execute(
                "UPDATE usuarios_global SET intentos_fallidos = %s, bloqueado_hasta = %s WHERE id = %s",
                (intentos, bloqueo, row['id'])
            )
            return None

        # Login OK
        conn.execute(
            "UPDATE usuarios_global SET intentos_fallidos = 0, bloqueado_hasta = NULL, ultimo_login = NOW() WHERE id = %s",
            (row['id'],)
        )
        conn.execute(
            "INSERT INTO audit_log (usuario_id, sistema, accion, ip) VALUES (%s, %s, %s, %s)",
            (row['id'], 'core', 'LOGIN_OK', ip)
        )
        return _row_to_user(row)


def create_session(usuario_id: int, sistema: str = 'hub', proyecto_activo_id: Optional[int] = None,
                   ip: Optional[str] = None, user_agent: Optional[str] = None) -> str:
    """Crea una sesión y devuelve el token (guardar en cookie pazguard_session).

    El token es aleatorio y se valida contra la tabla sessions. No codifica claims.
    Esto permite logout global (borrando la fila) con validación inmediata.
    """
    token = secrets.token_urlsafe(32)
    expira = datetime.now(timezone.utc) + timedelta(hours=config.SESSION_TTL_HOURS)
    with get_conn() as conn:
        conn.execute(
            """INSERT INTO sessions (token, usuario_id, proyecto_activo_id, sistema_origen, expira_en, ip, user_agent)
               VALUES (%s, %s, %s, %s, %s, %s, %s)""",
            (token, usuario_id, proyecto_activo_id, sistema, expira, ip, (user_agent or '')[:200])
        )
    return token


import threading as _threading
_last_purge_at: Optional[datetime] = None
_purge_lock = _threading.Lock()
_PURGE_INTERVAL_SECONDS = 3600  # 1h


def crear_handover_token(usuario_id: int, sistema_destino: str,
                          proyecto_activo_id: Optional[int] = None,
                          ip: Optional[str] = None,
                          ttl_segundos: int = 60) -> str:
    """Lote 100 C1: crea handover token efimero one-time-use para SSO.

    El hub llama esto en /ir/<sistema> en lugar de pasar el session token.
    Cuando el satelite reciba el token via ?kt= y llame validate_session,
    el token se consume automaticamente (ver _consumir_handover_token).

    Args:
        usuario_id: dueño del token
        sistema_destino: 'ops', 'flota', 'logistica', etc - para auditoria
        proyecto_activo_id: opcional, proyecto activo a heredar
        ip: opcional, IP del origen para auditoria
        ttl_segundos: TTL del token. Default 60s - debe ser corto.

    Returns:
        Token string (urlsafe, 32 bytes) que se pasa al satelite via ?kt=.
    """
    token = secrets.token_urlsafe(32)
    expira = datetime.now(timezone.utc) + timedelta(seconds=max(10, min(ttl_segundos, 300)))
    with get_conn() as conn:
        conn.execute(
            """INSERT INTO sso_handover_tokens
               (token, usuario_id, sistema_destino, proyecto_activo_id, expira_en, ip_origen)
               VALUES (%s, %s, %s, %s, %s, %s)""",
            (token, usuario_id, sistema_destino, proyecto_activo_id, expira, ip)
        )
    return token


def _consumir_handover_token(token: str) -> Optional[dict]:
    """Lote 100 C1: si el token es un handover valido, lo marca consumido
    atomicamente y crea una sesion normal. Retorna dict tipo session o None.

    UPDATE ... WHERE consumido_en IS NULL RETURNING ... evita TOCTOU - dos
    requests concurrentes con el mismo token: solo una gana.
    """
    now = datetime.now(timezone.utc)
    with get_conn() as conn:
        # Consumir atomicamente
        row = conn.execute(
            """UPDATE sso_handover_tokens
               SET consumido_en = NOW()
               WHERE token = %s
                 AND consumido_en IS NULL
                 AND expira_en > NOW()
               RETURNING usuario_id, sistema_destino, proyecto_activo_id, ip_origen""",
            (token,)
        ).fetchone()
        if not row:
            return None
        # Verificar usuario activo
        u = conn.execute(
            "SELECT id, username, nombre_completo, rol_global, activo "
            "FROM usuarios_global WHERE id = %s",
            (row['usuario_id'],)
        ).fetchone()
        if not u or not u.get('activo'):
            return None
        # Crear sesion local "normal" para el satelite. Esta sesion vence
        # con el TTL standard (SESSION_TTL_HOURS) y se trata igual que un
        # login normal a partir de aqui. El handover token queda consumido.
        new_token = secrets.token_urlsafe(32)
        expira = now + timedelta(hours=config.SESSION_TTL_HOURS)
        conn.execute(
            """INSERT INTO sessions
               (token, usuario_id, proyecto_activo_id, sistema_origen, expira_en, ip)
               VALUES (%s, %s, %s, %s, %s, %s)""",
            (new_token, u['id'], row.get('proyecto_activo_id'),
             row.get('sistema_destino') or 'sso', expira, row.get('ip_origen'))
        )
        # Retornar shape compatible con validate_session() - el satelite
        # NO necesita saber que fue handover.
        return {
            'token': new_token,
            'usuario_id': u['id'],
            'username': u['username'],
            'nombre_completo': u.get('nombre_completo'),
            'rol_global': u.get('rol_global'),
            'proyecto_activo_id': row.get('proyecto_activo_id'),
            'sistema_origen': row.get('sistema_destino'),
            'expira_en': expira,
            '_from_handover': True,  # marker para callers que quieran emitir cookie con este new_token
        }


def purge_expired_handover_tokens() -> int:
    """Limpia handover tokens expirados o consumidos hace >24h."""
    with get_conn() as conn:
        r = conn.execute(
            "DELETE FROM sso_handover_tokens "
            "WHERE expira_en <= NOW() OR consumido_en < NOW() - INTERVAL '24 hours'"
        )
        return r.rowcount


def validate_session(token: Optional[str]) -> Optional[dict]:
    """Valida un token de sesión. Retorna dict con datos de sesión + usuario o None.

    Renueva automáticamente ultima_actividad (throttle de 60s para no escribir en cada request).

    FIX lote 100 C1: si el token es un handover one-time-use (creado por el
    hub vía /ir/<sistema>), lo consume atomicamente y crea sesion normal.
    Transparente para satelites: siguen llamando validate_session(kt) como
    antes, pero el handover se invalida al primer uso.

    FIX audit pasada 1 CRITICO #1: auto-purge de sesiones expiradas cada 1h.
    FIX audit pasada 3 CRITICO N1: race condition - varios workers pueden
    pasar el check sin lock -> N DELETEs paralelos -> contencion tabla
    sessions. Ahora con threading.Lock (solo 1 worker del proceso ejecuta
    el DELETE; entre procesos gunicorn la peor caso es K DELETEs en lugar
    de N, donde K = num workers, manejable). Tambien LIMIT 10000 para no
    bloquear si tabla acumulo mucho antes del fix.
    """
    global _last_purge_at
    if not token:
        return None

    # Lote 100 C1: probar primero como handover. Si lo es, lo consume y crea
    # sesion normal - el satelite recibe los datos de la sesion nueva.
    handover_result = _consumir_handover_token(token)
    if handover_result is not None:
        return handover_result

    now = datetime.now(timezone.utc)

    # Auto-purge cada 1h: protected by lock (intra-process)
    should_purge = False
    with _purge_lock:
        if _last_purge_at is None or (now - _last_purge_at).total_seconds() > _PURGE_INTERVAL_SECONDS:
            _last_purge_at = now
            should_purge = True

    if should_purge:
        try:
            with get_conn() as conn:
                # LIMIT batched para no bloquear con tabla acumulada
                conn.execute(
                    "DELETE FROM sessions WHERE token IN ("
                    "SELECT token FROM sessions WHERE expira_en <= NOW() LIMIT 10000"
                    ")"
                )
        except Exception:
            pass  # no fatal: solo limpieza opportunistica

    with get_conn() as conn:
        row = conn.execute(
            """SELECT s.*, u.username, u.nombre_completo, u.rol_global,
                      u.activo as user_activo, u.bloqueado_hasta as user_bloqueado_hasta,
                      u.pin_rotated_at as user_pin_rotated_at
               FROM sessions s
               INNER JOIN usuarios_global u ON u.id = s.usuario_id
               WHERE s.token = %s""",
            (token,)
        ).fetchone()
        if not row:
            return None
        if row['expira_en'] <= now:
            return None
        if not row.get('user_activo'):
            return None
        # FIX audit pasada 3 CRITICO N2: respetar bloqueo aplicado por admin
        # despues de crear la sesion. Antes las sesiones activas ignoraban
        # bloqueo manual.
        bloqueado = row.get('user_bloqueado_hasta')
        if bloqueado and bloqueado > now:
            return None
        # FIX audit pasada 3 CRITICO N2: invalidar sesiones emitidas ANTES
        # del ultimo cambio de PIN. Antes sesiones zombie eran validas 12h
        # tras compromiso/cambio de PIN.
        pin_rot = row.get('user_pin_rotated_at')
        sess_creada = row.get('creado_en')
        if pin_rot and sess_creada and pin_rot > sess_creada:
            return None

        # Throttle de ultima_actividad (60s)
        ultima = row.get('ultima_actividad')
        if not ultima or (now - ultima).total_seconds() > 60:
            conn.execute("UPDATE sessions SET ultima_actividad = NOW() WHERE token = %s", (token,))

        return {
            'token': token,
            'usuario_id': row['usuario_id'],
            'username': row['username'],
            'nombre_completo': row.get('nombre_completo'),
            'rol_global': row.get('rol_global'),
            'proyecto_activo_id': row.get('proyecto_activo_id'),
            'sistema_origen': row.get('sistema_origen'),
            'expira_en': row['expira_en'],
        }


def switch_proyecto(token: str, proyecto_id: int) -> bool:
    """Cambia el proyecto activo de una sesión existente.

    FIX audit pasada 1 CRITICO #2 (IDOR cross-tenant): valida que el
    usuario de la sesion tenga asignacion al proyecto_id solicitado.
    Antes: UPDATE incondicional -> cualquier usuario podia setear
    proyecto_activo a id ajeno y, vez de los consumidores filtrando por
    session['proyecto_activo_id'], le entregaban data de proyectos
    donde NO estaba asignado. Bug se manifestaba en 6 sistemas.
    """
    with get_conn() as conn:
        # FIX audit pasada 3 CRITICO N3: leer rol_global FRESH desde
        # usuarios_global (la columna no existe en sessions; antes
        # rol_global era siempre None -> sin bug real hoy, pero latente).
        sess = conn.execute(
            """SELECT s.usuario_id, u.rol_global
               FROM sessions s
               INNER JOIN usuarios_global u ON u.id = s.usuario_id
               WHERE s.token = %s""",
            (token,)
        ).fetchone()
        if not sess:
            return False
        # Admin global puede switch a cualquier proyecto activo
        if (sess.get('rol_global') or '').lower() != 'admin':
            asignado = conn.execute(
                "SELECT 1 FROM usuario_proyecto_rol "
                "WHERE usuario_id = %s AND proyecto_id = %s",
                (sess['usuario_id'], proyecto_id)
            ).fetchone()
            if not asignado:
                return False
        # Validar que el proyecto existe y esta activo
        proy = conn.execute(
            "SELECT 1 FROM proyectos WHERE id = %s AND activo = TRUE",
            (proyecto_id,)
        ).fetchone()
        if not proy:
            return False

        r = conn.execute(
            "UPDATE sessions SET proyecto_activo_id = %s WHERE token = %s",
            (proyecto_id, token)
        )
        return r.rowcount > 0


def logout(token: str) -> bool:
    """Cierra una sesión específica."""
    with get_conn() as conn:
        r = conn.execute("DELETE FROM sessions WHERE token = %s", (token,))
        return r.rowcount > 0


def logout_all(usuario_id: int) -> int:
    """Cierra todas las sesiones de un usuario. Útil tras cambio de PIN."""
    with get_conn() as conn:
        r = conn.execute("DELETE FROM sessions WHERE usuario_id = %s", (usuario_id,))
        return r.rowcount


def change_pin(usuario_id: int, nuevo_pin: str) -> bool:
    """Actualiza pin_hash + pin_rotated_at (=NOW). Auto-invalida sesiones
    emitidas antes de la rotacion (via validate_session check de pin_rotated_at).

    FIX audit pasada 3 CRITICO N2: helper para que los sistemas consumidores
    centralicen la rotacion. Sistemas legacy que solo hacen UPDATE pin_hash
    sin setear pin_rotated_at dejan sesiones viejas validas 12h - usar este
    helper en lugar.
    """
    if not nuevo_pin or len(nuevo_pin) < 4:
        return False
    with get_conn() as conn:
        r = conn.execute(
            "UPDATE usuarios_global SET pin_hash = %s, pin_rotated_at = NOW(), "
            "intentos_fallidos = 0, bloqueado_hasta = NULL WHERE id = %s",
            (hash_pin(nuevo_pin), usuario_id)
        )
        return r.rowcount > 0


def purge_expired_sessions() -> int:
    """Limpia sesiones expiradas. Llamar periódicamente (cron)."""
    with get_conn() as conn:
        r = conn.execute("DELETE FROM sessions WHERE expira_en <= NOW()")
        return r.rowcount


# ── Compatibilidad con firma itsdangerous (para cookies cross-domain sin BD) ──

def signed_token(payload: dict) -> str:
    """Firma un payload y devuelve un token. Útil para cookies stateless."""
    return _get_serializer().dumps(payload)


def verify_signed(token: str, max_age_seconds: Optional[int] = None) -> Optional[dict]:
    """Verifica y decodifica un token firmado. None si inválido/expirado."""
    if not token:
        return None
    try:
        max_age = max_age_seconds if max_age_seconds is not None else config.SESSION_TTL_HOURS * 3600
        return _get_serializer().loads(token, max_age=max_age)
    except SignatureExpired:
        return None
    except BadSignature:
        return None
