"""Smoke tests — verifica que todos los módulos cargan sin error."""
import importlib


MODULOS = [
    'pazguard_core',
    'pazguard_core.auth',
    'pazguard_core.config',
    'pazguard_core.db',
    'pazguard_core.migrations',
    'pazguard_core.permisos',
    'pazguard_core.projects',
    'pazguard_core.templates',
]


def test_todos_los_modulos_importan():
    for mod in MODULOS:
        m = importlib.import_module(mod)
        assert m is not None, f'no se pudo importar {mod}'


def test_version_definida():
    import pazguard_core
    assert hasattr(pazguard_core, '__version__')
    assert pazguard_core.__version__, 'version vacía'


def test_migrations_schema_sql_es_lista_no_vacia():
    """SCHEMA_SQL debe contener al menos las tablas del core."""
    from pazguard_core import migrations
    assert isinstance(migrations.SCHEMA_SQL, list)
    assert len(migrations.SCHEMA_SQL) > 0


def test_migrations_sql_son_strings_create_table():
    from pazguard_core import migrations
    # Al menos una sentencia CREATE TABLE
    has_create = any('CREATE TABLE' in s.upper() for s in migrations.SCHEMA_SQL if isinstance(s, str))
    assert has_create, 'SCHEMA_SQL sin CREATE TABLE'


def test_migrations_incluye_tabla_proyectos():
    from pazguard_core import migrations
    sql_join = ' '.join(s for s in migrations.SCHEMA_SQL if isinstance(s, str)).lower()
    assert 'proyectos' in sql_join


def test_migrations_incluye_tabla_usuarios():
    from pazguard_core import migrations
    sql_join = ' '.join(s for s in migrations.SCHEMA_SQL if isinstance(s, str)).lower()
    assert 'usuarios_global' in sql_join or 'usuarios' in sql_join


def test_database_url_acepta_core_database_url_fallback(monkeypatch):
    """`CORE_DATABASE_URL` debe ser usado si `DATABASE_URL` no está seteada.

    Esto evita el bug donde sistemas satélite tienen que mapear manualmente
    la variable antes del import de pazguard_core (race con el import eager).
    """
    monkeypatch.delenv('DATABASE_URL', raising=False)
    monkeypatch.setenv('CORE_DATABASE_URL', 'postgresql://test:test@host:5432/dbtest')
    from pazguard_core import config
    importlib.reload(config)
    assert config.DATABASE_URL == 'postgresql://test:test@host:5432/dbtest'


def test_database_url_prefiere_database_url_sobre_core(monkeypatch):
    """Si AMBAS están, gana DATABASE_URL (backward-compat con pazguard-rrhh)."""
    monkeypatch.setenv('DATABASE_URL', 'postgresql://primary:x@h:5432/main')
    monkeypatch.setenv('CORE_DATABASE_URL', 'postgresql://fallback:y@h:5432/main')
    from pazguard_core import config
    importlib.reload(config)
    assert config.DATABASE_URL == 'postgresql://primary:x@h:5432/main'
