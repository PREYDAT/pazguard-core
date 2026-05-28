"""Helpers para ubicaciones (arbol jerarquico).

Tabla `ubicaciones` (lote 87 schema): PROYECTO > SITIO > UBICACION > ACTIVIDAD.
Usado por logistica para asignar items/movimientos a cualquier nivel.

Ver: AUDITORIA_PAZGUARD_SUITE/10_MODELO_CONCEPTUAL_MULTI_PROYECTO.md §6.
"""
from __future__ import annotations

from typing import Optional, List

from .db import get_conn


TIPOS_UBICACION = ('PROYECTO', 'SITIO', 'UBICACION', 'ACTIVIDAD')


def crear_ubicacion(
    proyecto_id: int,
    codigo: str,
    nombre: str,
    tipo: str,
    *,
    parent_id: Optional[int] = None,
    descripcion: Optional[str] = None,
) -> int:
    if tipo not in TIPOS_UBICACION:
        raise ValueError(f"tipo invalido: {tipo!r}. Validos: {TIPOS_UBICACION}")
    if not codigo or not nombre:
        raise ValueError("codigo y nombre son obligatorios")

    with get_conn() as conn:
        r = conn.execute(
            """INSERT INTO ubicaciones
               (proyecto_id, parent_id, tipo, codigo, nombre, descripcion)
               VALUES (%s, %s, %s, %s, %s, %s)
               ON CONFLICT (proyecto_id, codigo) DO UPDATE SET
                 nombre = EXCLUDED.nombre,
                 tipo = EXCLUDED.tipo,
                 parent_id = EXCLUDED.parent_id,
                 descripcion = EXCLUDED.descripcion
               RETURNING id""",
            (proyecto_id, parent_id, tipo, codigo, nombre, descripcion)
        )
        return r.fetchone()['id']


def get_ubicacion(proyecto_id: int, codigo: str) -> Optional[dict]:
    with get_conn() as conn:
        r = conn.execute(
            "SELECT * FROM ubicaciones WHERE proyecto_id = %s AND codigo = %s",
            (proyecto_id, codigo)
        ).fetchone()
    return dict(r) if r else None


def listar_ubicaciones(
    proyecto_id: int,
    *,
    tipo: Optional[str] = None,
    parent_id: Optional[int] = None,
    activas: bool = True,
) -> List[dict]:
    where = ["proyecto_id = %s"]
    params: list = [proyecto_id]
    if tipo:
        where.append("tipo = %s")
        params.append(tipo)
    if parent_id is not None:
        where.append("parent_id = %s")
        params.append(parent_id)
    if activas:
        where.append("activo = TRUE")
    sql = f"""
        SELECT * FROM ubicaciones
        WHERE {' AND '.join(where)}
        ORDER BY tipo, codigo
    """
    with get_conn() as conn:
        rows = conn.execute(sql, tuple(params)).fetchall()
    return [dict(r) for r in rows]


def arbol_ubicaciones(proyecto_id: int) -> List[dict]:
    """Devuelve el árbol completo del proyecto como lista plana con
    metadata de nivel (0=raíz). Para render como árbol en UI."""
    with get_conn() as conn:
        rows = conn.execute(
            """WITH RECURSIVE arbol AS (
                 SELECT u.*, 0 AS nivel, ARRAY[u.id] AS path
                 FROM ubicaciones u
                 WHERE u.proyecto_id = %s AND u.parent_id IS NULL AND u.activo
                 UNION ALL
                 SELECT u.*, a.nivel + 1, a.path || u.id
                 FROM ubicaciones u
                 INNER JOIN arbol a ON u.parent_id = a.id
                 WHERE u.activo
               )
               SELECT * FROM arbol ORDER BY path""",
            (proyecto_id,)
        ).fetchall()
    return [dict(r) for r in rows]


def desactivar_ubicacion(ubicacion_id: int) -> bool:
    with get_conn() as conn:
        r = conn.execute(
            "UPDATE ubicaciones SET activo = FALSE WHERE id = %s",
            (ubicacion_id,)
        )
        return r.rowcount > 0


def seed_estructura_basica(proyecto_id: int) -> dict:
    """Crea estructura mínima recomendada para un proyecto minero:

    Proyecto X
    ├── Bocamina (SITIO)
    │   ├── Almacén bocamina (UBICACION)
    │   ├── Cancha mineral (UBICACION)
    │   └── Frente labores (UBICACION)
    └── Campamento (SITIO)
        ├── Almacén general (UBICACION)
        ├── Comedor (UBICACION)
        └── Oficinas (UBICACION)

    Idempotente: usa ON CONFLICT del crear_ubicacion.
    """
    estructura = [
        ('SITIO', 'BOCAMINA', 'Bocamina', None, [
            ('UBICACION', 'BOCAMINA-ALMACEN', 'Almacén bocamina'),
            ('UBICACION', 'BOCAMINA-CANCHA', 'Cancha mineral'),
            ('UBICACION', 'BOCAMINA-FRENTE', 'Frente labores'),
        ]),
        ('SITIO', 'CAMPAMENTO', 'Campamento', None, [
            ('UBICACION', 'CAMP-ALMACEN', 'Almacén general'),
            ('UBICACION', 'CAMP-COMEDOR', 'Comedor'),
            ('UBICACION', 'CAMP-OFICINAS', 'Oficinas'),
        ]),
    ]
    creadas = 0
    for tipo, codigo, nombre, _, hijos in estructura:
        parent_id = crear_ubicacion(proyecto_id, codigo, nombre, tipo)
        creadas += 1
        for ht, hc, hn in hijos:
            crear_ubicacion(proyecto_id, hc, hn, ht, parent_id=parent_id)
            creadas += 1
    return {'creadas_o_actualizadas': creadas}
