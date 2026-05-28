"""Tests del logger estructurado JSON.

Valida:
- Campos siempre presentes (ts, level, logger, msg, service)
- Extras vía logger.info("...", extra={...})
- Exc info captura tipo + mensaje + traceback
- Formato del timestamp es ISO 8601 con sufijo Z
- LOG_FORMAT=json activa JSON; default es plain
- setup_logging es idempotente (no duplica handlers)
- Valores no-serializables se convierten a str
"""
import json
import logging
import io
import sys

import pytest


@pytest.fixture
def capture_log():
    """Captura stdout y devuelve la línea JSON o texto emitida."""
    from pazguard_core.logging_json import setup_logging
    buf = io.StringIO()
    # Redirige stdout durante setup
    old = sys.stdout
    sys.stdout = buf
    setup_logging(level='DEBUG', service='test-service', format='json')
    # El handler se queda apuntando al stdout original — re-bind
    root = logging.getLogger()
    root.handlers[0].stream = buf
    yield buf
    sys.stdout = old
    # Limpiar handlers para no afectar otros tests
    for h in list(root.handlers):
        root.removeHandler(h)


def test_campos_basicos(capture_log):
    log = logging.getLogger('app.test')
    log.info('hola mundo')
    line = capture_log.getvalue().strip()
    data = json.loads(line)
    assert data['msg'] == 'hola mundo'
    assert data['level'] == 'INFO'
    assert data['logger'] == 'app.test'
    assert data['service'] == 'test-service'
    assert 'ts' in data


def test_timestamp_iso_8601_con_z(capture_log):
    log = logging.getLogger('app.test')
    log.info('msg')
    data = json.loads(capture_log.getvalue().strip())
    assert data['ts'].endswith('Z')
    # Estructura ISO 8601: 2026-05-05T20:15:32.123Z
    assert 'T' in data['ts']


def test_extras_se_incluyen(capture_log):
    log = logging.getLogger('app.test')
    log.info('Login OK', extra={'usuario_id': 42, 'ip': '1.2.3.4', 'proyecto_id': 7})
    data = json.loads(capture_log.getvalue().strip())
    assert data['usuario_id'] == 42
    assert data['ip'] == '1.2.3.4'
    assert data['proyecto_id'] == 7


def test_exc_info_captura_traceback(capture_log):
    log = logging.getLogger('app.test')
    try:
        raise ValueError('algo malo pasó')
    except ValueError:
        log.exception('catch')
    data = json.loads(capture_log.getvalue().strip())
    assert data['exc_type'] == 'ValueError'
    assert 'algo malo pasó' in data['exc_msg']
    assert 'traceback' in data
    assert 'ValueError' in data['traceback']


def test_diferentes_niveles(capture_log):
    log = logging.getLogger('app.test')
    log.debug('d')
    log.info('i')
    log.warning('w')
    log.error('e')
    log.critical('c')
    lines = [l for l in capture_log.getvalue().strip().split('\n') if l]
    levels = [json.loads(l)['level'] for l in lines]
    assert levels == ['DEBUG', 'INFO', 'WARNING', 'ERROR', 'CRITICAL']


def test_valor_no_serializable_se_convierte_a_str(capture_log):
    log = logging.getLogger('app.test')
    class Foo:
        def __repr__(self):
            return 'Foo()'
    log.info('msg', extra={'obj': Foo()})
    data = json.loads(capture_log.getvalue().strip())
    assert data['obj'] == 'Foo()'


def test_setup_logging_es_idempotente():
    """Llamar setup_logging 2x no duplica handlers."""
    from pazguard_core.logging_json import setup_logging
    setup_logging(level='INFO', service='x', format='json')
    setup_logging(level='INFO', service='x', format='json')
    root = logging.getLogger()
    assert len(root.handlers) == 1


def test_format_plain_no_es_json():
    """LOG_FORMAT=plain emite texto humano, no JSON."""
    from pazguard_core.logging_json import setup_logging
    buf = io.StringIO()
    setup_logging(level='INFO', service='x', format='plain')
    root = logging.getLogger()
    root.handlers[0].stream = buf
    log = logging.getLogger('app.test')
    log.info('hello')
    out = buf.getvalue()
    # No es JSON parseable
    with pytest.raises(json.JSONDecodeError):
        json.loads(out.strip())
    # Pero contiene el mensaje
    assert 'hello' in out
    # Cleanup
    for h in list(root.handlers):
        root.removeHandler(h)


def test_env_log_format_default_es_plain(monkeypatch):
    """Sin LOG_FORMAT setteado, default es plain."""
    from pazguard_core.logging_json import setup_logging
    monkeypatch.delenv('LOG_FORMAT', raising=False)
    buf = io.StringIO()
    setup_logging(level='INFO', service='x')  # sin format=
    root = logging.getLogger()
    root.handlers[0].stream = buf
    logging.getLogger('app').info('test')
    out = buf.getvalue()
    with pytest.raises(json.JSONDecodeError):
        json.loads(out.strip())
    for h in list(root.handlers):
        root.removeHandler(h)


def test_env_log_format_json_activa_json(monkeypatch):
    """LOG_FORMAT=json en env activa JSON."""
    from pazguard_core.logging_json import setup_logging
    monkeypatch.setenv('LOG_FORMAT', 'json')
    buf = io.StringIO()
    setup_logging(level='INFO', service='pazguard-hub')
    root = logging.getLogger()
    root.handlers[0].stream = buf
    logging.getLogger('app').info('test')
    data = json.loads(buf.getvalue().strip())
    assert data['service'] == 'pazguard-hub'
    for h in list(root.handlers):
        root.removeHandler(h)
