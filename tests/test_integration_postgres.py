"""Tests de integración con Postgres real.

Estos tests requieren un Postgres accesible. Se saltan automáticamente si
no está disponible. Para ejecutar manualmente:

    # Opción 1: Postgres local con DB de pruebas
    export DATABASE_URL_TEST=postgresql://user:pass@localhost:5432/test_pazguard
    pytest -m integration

    # Opción 2: en CI con servicio docker:postgres adjunto
    export DATABASE_URL_TEST=postgresql://postgres:postgres@localhost:5432/postgres
    pytest -m integration

⚠️ ATENCIÓN: estos tests llaman `reset_dangerous()` que ELIMINA todas las
tablas del core. NO apuntar nunca a la BD de producción.

Validan:
- migraciones idempotentes (correr 2x sin errores)
- CRUD de usuarios + login + bloqueo por intentos fallidos
- crear proyecto + asignar usuarios con roles
- crear sesión + validar + logout + logout_all
- switch_proyecto + auditoría
- jerarquía de permisos
"""
import os
import sys
import pytest

# Skip global del módulo si no hay Postgres de test configurado
DATABASE_URL_TEST = os.environ.get('DATABASE_URL_TEST')

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        not DATABASE_URL_TEST,
        reason="Postgres de integración no disponible (define DATABASE_URL_TEST)"
    ),
]


# Override de DATABASE_URL para apuntar al de tests
if DATABASE_URL_TEST:
    os.environ['DATABASE_URL'] = DATABASE_URL_TEST
    # Forzar recarga del módulo config si ya estaba importado
    for mod in list(sys.modules.keys()):
        if mod.startswith('pazguard_core'):
            del sys.modules[mod]


@pytest.fixture
def pg_clean():
    """Resetea el schema antes y después de cada test.
    Garantiza tests aislados sin dependencias entre sí.
    """
    from pazguard_core import migrations
    migrations.reset_dangerous()
    migrations.run()
    yield
    migrations.reset_dangerous()


# ── Migraciones ─────────────────────────────────────────────────

def test_migrations_se_ejecutan_sin_errores(pg_clean):
    """Smoke: las migraciones se aplican."""
    from pazguard_core.db import get_conn
    with get_conn() as conn:
        # Las tablas principales existen
        for tabla in ('proyectos', 'usuarios_global', 'sessions',
                      'usuario_proyecto_rol', 'audit_log',
                      'proyecto_cuentas', 'proyecto_categorias',
                      'plantillas_proyecto'):
            row = conn.execute(
                "SELECT to_regclass(%s) AS existe", (f'public.{tabla}',)
            ).fetchone()
            assert row['existe'] is not None, f'Tabla {tabla} no existe'


def test_migrations_idempotentes(pg_clean):
    """Correr migraciones 2x no debe fallar (DDL es idempotente)."""
    from pazguard_core import migrations
    migrations.run()
    migrations.run()  # 2da pasada — no debe explotar


# ── Usuarios + login ───────────────────────────────────────────

def _crear_usuario(username='alex', pin='1234', rol='admin'):
    """Helper: crea un usuario directo en BD para tests."""
    from pazguard_core.auth import hash_pin
    from pazguard_core.db import get_conn
    with get_conn() as conn:
        row = conn.execute(
            """INSERT INTO usuarios_global (username, pin_hash, nombre_completo, rol_global)
               VALUES (%s, %s, %s, %s) RETURNING id""",
            (username, hash_pin(pin), f'Test {username}', rol)
        ).fetchone()
        return row['id']


def test_login_credenciales_correctas(pg_clean):
    from pazguard_core import auth
    _crear_usuario('alex', '1234')
    user = auth.login('alex', '1234')
    assert user is not None
    assert user['username'] == 'alex'
    assert user['activo'] is True


def test_login_credenciales_incorrectas_devuelve_none(pg_clean):
    from pazguard_core import auth
    _crear_usuario('alex', '1234')
    assert auth.login('alex', 'wrong') is None
    assert auth.login('noexiste', '1234') is None


def test_login_usuario_inactivo_no_logea(pg_clean):
    from pazguard_core import auth
    from pazguard_core.db import get_conn
    uid = _crear_usuario('alex', '1234')
    with get_conn() as conn:
        conn.execute("UPDATE usuarios_global SET activo = FALSE WHERE id = %s", (uid,))
    assert auth.login('alex', '1234') is None


def test_login_username_case_insensitive(pg_clean):
    from pazguard_core import auth
    _crear_usuario('Alex', '1234')
    # lower(username) en query → tanto Alex como alex funcionan
    assert auth.login('alex', '1234') is not None
    assert auth.login('ALEX', '1234') is not None


def test_login_bloqueo_tras_intentos_fallidos(pg_clean):
    """Tras 5 intentos fallidos, el usuario queda bloqueado."""
    from pazguard_core import auth, config
    _crear_usuario('alex', '1234')
    for _ in range(config.PIN_INTENTOS_MAX):
        auth.login('alex', 'wrong')
    # Próximo intento (ahora con PIN correcto) tampoco debe funcionar — bloqueado
    assert auth.login('alex', '1234') is None


# ── Sesiones ────────────────────────────────────────────────────

def test_create_y_validate_session(pg_clean):
    from pazguard_core import auth
    uid = _crear_usuario('alex', '1234')
    token = auth.create_session(uid, sistema='hub')
    assert token
    sesion = auth.validate_session(token)
    assert sesion is not None
    assert sesion['usuario_id'] == uid
    assert sesion['username'] == 'alex'


def test_validate_session_token_invalido(pg_clean):
    from pazguard_core import auth
    assert auth.validate_session('token-falso') is None
    assert auth.validate_session(None) is None
    assert auth.validate_session('') is None


def test_logout_invalida_sesion(pg_clean):
    from pazguard_core import auth
    uid = _crear_usuario('alex', '1234')
    token = auth.create_session(uid, sistema='hub')
    assert auth.validate_session(token) is not None
    auth.logout(token)
    assert auth.validate_session(token) is None


def test_logout_all_cierra_todas_las_sesiones_del_usuario(pg_clean):
    from pazguard_core import auth
    uid = _crear_usuario('alex', '1234')
    t1 = auth.create_session(uid, sistema='hub')
    t2 = auth.create_session(uid, sistema='facturas')
    t3 = auth.create_session(uid, sistema='ops')
    n = auth.logout_all(uid)
    assert n == 3
    assert auth.validate_session(t1) is None
    assert auth.validate_session(t2) is None
    assert auth.validate_session(t3) is None


def test_purge_expired_sessions(pg_clean):
    """Sesiones expiradas se eliminan; las activas no."""
    from pazguard_core import auth
    from pazguard_core.db import get_conn
    uid = _crear_usuario('alex', '1234')
    token_activo = auth.create_session(uid, sistema='hub')
    # Forzar expiración en BD
    with get_conn() as conn:
        conn.execute(
            """INSERT INTO sessions (token, usuario_id, sistema_origen, expira_en)
               VALUES (%s, %s, %s, NOW() - INTERVAL '1 hour')""",
            ('token-expirado', uid, 'hub')
        )
    n = auth.purge_expired_sessions()
    assert n >= 1
    # El activo sigue ahí
    assert auth.validate_session(token_activo) is not None


# ── Proyectos + permisos ────────────────────────────────────────

def test_crear_proyecto_y_listar_para_usuario(pg_clean):
    from pazguard_core import projects
    uid = _crear_usuario('alex', '1234')
    pid = projects.crear_proyecto(
        codigo='TEST_PROJ',
        nombre='Proyecto Test',
        tipo_indole='mineria',
        creado_por=uid
    )
    projects.asignar_usuario(uid, pid, rol='admin')
    lista = projects.list_for_user(uid)
    assert len(lista) == 1
    assert lista[0]['codigo'] == 'TEST_PROJ'
    assert lista[0]['rol'] == 'admin'


def test_user_has_role_jerarquia(pg_clean):
    """admin > contador > operador > visor."""
    from pazguard_core import projects
    uid = _crear_usuario('alex', '1234')
    pid = projects.crear_proyecto(codigo='P', nombre='P', tipo_indole='mineria', creado_por=uid)
    projects.asignar_usuario(uid, pid, rol='operador')

    # operador cumple visor (jerarquía 2 >= 1)
    assert projects.user_has_role(uid, pid, rol_min='visor') is True
    # operador NO cumple admin (2 < 4)
    assert projects.user_has_role(uid, pid, rol_min='admin') is False


def test_user_has_role_filtro_por_sistema(pg_clean):
    """sistemas=NULL → acceso a todos; sistemas=['ops'] → solo a ops."""
    from pazguard_core import projects
    uid = _crear_usuario('alex', '1234')
    pid = projects.crear_proyecto(codigo='P', nombre='P', tipo_indole='mineria', creado_por=uid)
    projects.asignar_usuario(uid, pid, rol='admin', sistemas=['ops', 'logistica'])

    assert projects.user_has_role(uid, pid, sistema='ops') is True
    assert projects.user_has_role(uid, pid, sistema='logistica') is True
    assert projects.user_has_role(uid, pid, sistema='facturas') is False


def test_asignar_usuario_es_idempotente(pg_clean):
    """Reasignar mismo (user, proyecto) actualiza el rol — no duplica."""
    from pazguard_core import projects
    from pazguard_core.db import get_conn
    uid = _crear_usuario('alex', '1234')
    pid = projects.crear_proyecto(codigo='P', nombre='P', tipo_indole='mineria', creado_por=uid)
    projects.asignar_usuario(uid, pid, rol='visor')
    projects.asignar_usuario(uid, pid, rol='admin')  # reemplaza
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT rol FROM usuario_proyecto_rol WHERE usuario_id=%s AND proyecto_id=%s",
            (uid, pid)
        ).fetchall()
    assert len(rows) == 1
    assert rows[0]['rol'] == 'admin'


def test_switch_proyecto_actualiza_session(pg_clean):
    from pazguard_core import auth, projects
    uid = _crear_usuario('alex', '1234')
    p1 = projects.crear_proyecto(codigo='P1', nombre='P1', tipo_indole='mineria', creado_por=uid)
    p2 = projects.crear_proyecto(codigo='P2', nombre='P2', tipo_indole='construccion', creado_por=uid)
    token = auth.create_session(uid, sistema='hub', proyecto_activo_id=p1)
    assert auth.validate_session(token)['proyecto_activo_id'] == p1
    auth.switch_proyecto(token, p2)
    assert auth.validate_session(token)['proyecto_activo_id'] == p2


# ── Audit log ──────────────────────────────────────────────────

def test_login_ok_genera_audit_entry(pg_clean):
    from pazguard_core import auth
    from pazguard_core.db import get_conn
    _crear_usuario('alex', '1234')
    auth.login('alex', '1234', ip='127.0.0.1')
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT accion, ip FROM audit_log WHERE accion = 'LOGIN_OK'"
        ).fetchall()
    assert len(rows) >= 1
    assert rows[0]['ip'] == '127.0.0.1'
