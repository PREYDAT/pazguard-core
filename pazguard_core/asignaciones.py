"""Helpers para asignaciones_proyecto (Capa 3 del modelo conceptual).

Pivot N:M entre usuarios_global y proyectos con rol específico, fechas y
dedicación. Un usuario puede tener MULTIPLES asignaciones activas a la
vez (cada una en un proyecto distinto con su propio rol).

Operaciones clave:
- asignar_a_proyecto: crea nueva asignacion (sin tocar otras)
- cerrar_asignacion: cierra (fecha_hasta=hoy) sin borrar
- rotar_asignacion: cierra la actual + abre una nueva (mover de proyecto)
- listar_asignaciones_activas: usado por pazguard-hub para el "menu proyectos"

Ver: AUDITORIA_PAZGUARD_SUITE/10_MODELO_CONCEPTUAL_MULTI_PROYECTO.md §2.
"""
from __future__ import annotations

from typing import Optional, List

from .db import get_conn


ROLES_VALIDOS = ('admin', 'supervisor', 'contador', 'operador', 'visor', 'mecanico')


def asignar_a_proyecto(
    usuario_global_id: int,
    proyecto_id: int,
    rol_en_proyecto: str,
    *,
    fecha_desde: Optional[str] = None,
    porcentaje_dedicacion: int = 100,
    observaciones: Optional[str] = None,
    creado_por: Optional[int] = None,
) -> int:
    """Crea una NUEVA asignacion. NO cierra las existentes - una persona
    puede tener varias asignaciones simultaneas a proyectos distintos.

    Para mover entre proyectos: usar rotar_asignacion() en su lugar.
    """
    if rol_en_proyecto not in ROLES_VALIDOS:
        raise ValueError(f"Rol invalido: {rol_en_proyecto!r}. Validos: {ROLES_VALIDOS}")
    if not (1 <= porcentaje_dedicacion <= 100):
        raise ValueError(f"porcentaje_dedicacion fuera de rango: {porcentaje_dedicacion}")

    with get_conn() as conn:
        r = conn.execute(
            """INSERT INTO asignaciones_proyecto
               (usuario_global_id, proyecto_id, rol_en_proyecto,
                fecha_desde, porcentaje_dedicacion, observaciones, creado_por)
               VALUES (%s, %s, %s, COALESCE(%s, CURRENT_DATE), %s, %s, %s)
               RETURNING id""",
            (usuario_global_id, proyecto_id, rol_en_proyecto,
             fecha_desde, porcentaje_dedicacion, observaciones, creado_por)
        )
        return r.fetchone()['id']


def cerrar_asignacion(asignacion_id: int, fecha_hasta: Optional[str] = None) -> bool:
    """Cierra una asignacion activa (fecha_hasta=hoy por default).
    NO borra registro: historico de roles preservado."""
    with get_conn() as conn:
        r = conn.execute(
            """UPDATE asignaciones_proyecto
               SET fecha_hasta = COALESCE(%s, CURRENT_DATE)
               WHERE id = %s AND fecha_hasta IS NULL""",
            (fecha_hasta, asignacion_id)
        )
        return r.rowcount > 0


def rotar_asignacion(
    usuario_global_id: int,
    proyecto_origen_id: int,
    proyecto_destino_id: int,
    nuevo_rol: str,
    *,
    fecha_cambio: Optional[str] = None,
    porcentaje_dedicacion: int = 100,
    observaciones: Optional[str] = None,
    creado_por: Optional[int] = None,
) -> dict:
    """Move atomico: cierra asignacion activa en origen + abre nueva en destino.

    Retorna {'cerrada_id': N, 'abierta_id': M}.
    Si no hay asignacion activa en origen, solo crea la nueva.
    """
    with get_conn() as conn:
        # Cerrar todas las asignaciones activas del usuario en proyecto_origen
        r_close = conn.execute(
            """UPDATE asignaciones_proyecto
               SET fecha_hasta = COALESCE(%s, CURRENT_DATE)
               WHERE usuario_global_id = %s AND proyecto_id = %s
                 AND fecha_hasta IS NULL
               RETURNING id""",
            (fecha_cambio, usuario_global_id, proyecto_origen_id)
        )
        cerradas = [row['id'] for row in r_close.fetchall()]

        # Abrir nueva
        r_open = conn.execute(
            """INSERT INTO asignaciones_proyecto
               (usuario_global_id, proyecto_id, rol_en_proyecto,
                fecha_desde, porcentaje_dedicacion, observaciones, creado_por)
               VALUES (%s, %s, %s, COALESCE(%s, CURRENT_DATE), %s, %s, %s)
               RETURNING id""",
            (usuario_global_id, proyecto_destino_id, nuevo_rol,
             fecha_cambio, porcentaje_dedicacion, observaciones, creado_por)
        )
        nueva_id = r_open.fetchone()['id']

    return {'cerradas_ids': cerradas, 'abierta_id': nueva_id}


def listar_asignaciones_activas(usuario_global_id: int) -> List[dict]:
    """Asignaciones ACTIVAS del usuario (fecha_hasta IS NULL).
    Usado por pazguard-hub para mostrar el menu de proyectos.
    """
    with get_conn() as conn:
        rows = conn.execute(
            """SELECT a.id, a.proyecto_id, a.rol_en_proyecto,
                      a.fecha_desde, a.porcentaje_dedicacion,
                      p.codigo as proyecto_codigo,
                      p.nombre as proyecto_nombre,
                      p.activo as proyecto_activo
               FROM asignaciones_proyecto a
               INNER JOIN proyectos p ON p.id = a.proyecto_id
               WHERE a.usuario_global_id = %s
                 AND a.fecha_hasta IS NULL
                 AND p.activo = TRUE
               ORDER BY p.nombre""",
            (usuario_global_id,)
        ).fetchall()
    return [dict(r) for r in rows]


def listar_asignaciones_de_proyecto(
    proyecto_id: int,
    *,
    incluir_historico: bool = False
) -> List[dict]:
    """Asignaciones activas (o todas) de un proyecto."""
    sql = """
        SELECT a.*, u.username, u.nombre_completo
        FROM asignaciones_proyecto a
        INNER JOIN usuarios_global u ON u.id = a.usuario_global_id
        WHERE a.proyecto_id = %s
    """
    if not incluir_historico:
        sql += " AND a.fecha_hasta IS NULL"
    sql += " ORDER BY a.fecha_desde DESC, u.nombre_completo"
    with get_conn() as conn:
        rows = conn.execute(sql, (proyecto_id,)).fetchall()
    return [dict(r) for r in rows]


def usuario_tiene_acceso_a(usuario_global_id: int, proyecto_id: int) -> bool:
    """Helper: True si el usuario tiene asignacion ACTIVA al proyecto.
    Usado por auth.switch_proyecto (lote 85 fix C2 IDOR cross-tenant).
    """
    with get_conn() as conn:
        r = conn.execute(
            """SELECT 1 FROM asignaciones_proyecto
               WHERE usuario_global_id = %s AND proyecto_id = %s
                 AND fecha_hasta IS NULL""",
            (usuario_global_id, proyecto_id)
        ).fetchone()
    return r is not None
