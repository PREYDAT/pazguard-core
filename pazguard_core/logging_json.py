"""Logger estructurado JSON para parseo en Railway / CloudWatch / Datadog.

Activación opcional vía env var:
    LOG_FORMAT=json    → JSON estructurado (producción)
    LOG_FORMAT=plain   → texto humano (default, dev local)

Uso desde cualquier sistema de la suite:

    from pazguard_core.logging_json import setup_logging
    setup_logging(level='INFO', service='pazguard-hub')

    logger.info("Login OK", extra={'usuario_id': 42, 'ip': '1.2.3.4'})

Salida JSON ejemplo:
    {"ts":"2026-05-05T20:15:32.123Z","level":"INFO","logger":"app.routes.auth_ui",
     "msg":"Login OK","service":"pazguard-hub","usuario_id":42,"ip":"1.2.3.4"}

Campos siempre presentes:
    ts, level, logger, msg, service.

Campos opcionales (si están en el LogRecord o vienen en extra=):
    usuario_id, proyecto_id, sistema, ip, exc_info, traceback.

Es compatible con `logging.basicConfig` — si setup_logging se llama 2x,
la 2da llamada gana (idempotente para hot-reload de uvicorn).
"""
import json
import logging
import os
import sys
from datetime import datetime, timezone


# Campos del LogRecord estándar que NO queremos serializar como "extras"
# (son los ya cubiertos por keys propios de la salida JSON)
_RESERVED = {
    'name', 'msg', 'args', 'levelname', 'levelno', 'pathname', 'filename',
    'module', 'exc_info', 'exc_text', 'stack_info', 'lineno', 'funcName',
    'created', 'msecs', 'relativeCreated', 'thread', 'threadName',
    'processName', 'process', 'taskName',
}


class JsonFormatter(logging.Formatter):
    """Formatea LogRecord como una línea JSON.

    Args:
        service: nombre del servicio (`pazguard-hub`, `pazguard-rrhh`, etc).
                 Aparece como campo `service` en cada línea.
    """

    def __init__(self, service: str = 'unknown'):
        super().__init__()
        self.service = service

    def format(self, record: logging.LogRecord) -> str:
        # Timestamp ISO 8601 UTC con sufijo Z
        ts = datetime.fromtimestamp(record.created, tz=timezone.utc).isoformat()
        if ts.endswith('+00:00'):
            ts = ts[:-6] + 'Z'

        out = {
            'ts': ts,
            'level': record.levelname,
            'logger': record.name,
            'msg': record.getMessage(),
            'service': self.service,
        }

        # Campos extras pasados via logger.info("...", extra={'key': value})
        for k, v in record.__dict__.items():
            if k in _RESERVED or k.startswith('_'):
                continue
            try:
                # Convertir si no es serializable
                json.dumps(v, default=str)
                out[k] = v
            except (TypeError, ValueError):
                out[k] = str(v)

        # Excepción capturada
        if record.exc_info:
            out['exc_type'] = record.exc_info[0].__name__ if record.exc_info[0] else None
            out['exc_msg'] = str(record.exc_info[1]) if record.exc_info[1] else None
            out['traceback'] = self.formatException(record.exc_info)

        return json.dumps(out, ensure_ascii=False, default=str)


def setup_logging(level: str = 'INFO', service: str = 'unknown',
                  format: str | None = None) -> None:
    """Inicializa el root logger según LOG_FORMAT.

    Args:
        level: nivel mínimo (DEBUG, INFO, WARNING, ERROR, CRITICAL).
        service: nombre del servicio que aparecerá en cada línea JSON.
        format: 'json' o 'plain'. Si None, lee de env LOG_FORMAT (default: plain).
    """
    fmt = (format or os.environ.get('LOG_FORMAT') or 'plain').lower()

    root = logging.getLogger()
    root.setLevel(getattr(logging, level.upper(), logging.INFO))

    # Quitar handlers previos para que llamadas repetidas no dupliquen output
    for h in list(root.handlers):
        root.removeHandler(h)

    handler = logging.StreamHandler(sys.stdout)
    if fmt == 'json':
        handler.setFormatter(JsonFormatter(service=service))
    else:
        handler.setFormatter(logging.Formatter(
            '%(asctime)s %(name)s %(levelname)s %(message)s'
        ))
    root.addHandler(handler)

    # Bajar verbosidad de librerías ruidosas en producción
    logging.getLogger('uvicorn.access').setLevel(logging.WARNING)
    logging.getLogger('httpx').setLevel(logging.WARNING)
