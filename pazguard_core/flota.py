"""Helpers para flota_catalogo + flota_asignaciones (Capa 2 modelo conceptual).

Catálogo de equipos transversal a PAZGUARD SA. Cada equipo se asigna a un
proyecto con fecha_desde/hasta. Permite rotación entre proyectos
preservando historial.

Operaciones clave:
- crear_equipo / actualizar_equipo / listar_equipos
- asignar_equipo / cerrar_asignacion / rotar_equipo
- listar_equipos_de_proyecto

Ver: AUDITORIA_PAZGUARD_SUITE/10_MODELO_CONCEPTUAL_MULTI_PROYECTO.md §5.
"""
from __future__ import annotations

from typing import Optional, List

from .db import get_conn


TIPOS_EQUIPO_VALIDOS = (
    'jumbo', 'scoop', 'camion', 'volquete', 'camioneta', 'pickup',
    'grupo_electrogeno', 'compresora', 'perforadora', 'jackleg',
    'cargador', 'excavadora', 'retro', 'otro'
)


def crear_equipo(
    codigo: str,
    nombre: str,
    *,
    marca: Optional[str] = None,
    modelo: Optional[str] = None,
    anio: Optional[int] = None,
    tipo: Optional[str] = None,
    propio_o_alquilado: str = 'PROPIO',
    placa: Optional[str] = None,
    serie: Optional[str] = None,
    valor_compra: Optional[float] = None,
    moneda: str = 'USD',
    fecha_compra: Optional[str] = None,
    soat_vence: Optional[str] = None,
    revision_tecnica_vence: Optional[str] = None,
    observaciones: Optional[str] = None,
) -> int:
    """Crea equipo en catálogo central. UPSERT por código."""
    if not codigo or not nombre:
        raise ValueError("codigo y nombre son obligatorios")
    if propio_o_alquilado not in ('PROPIO', 'ALQUILADO'):
        raise ValueError(f"propio_o_alquilado invalido: {propio_o_alquilado}")

    with get_conn() as conn:
        r = conn.execute(
            """INSERT INTO flota_catalogo
               (codigo, nombre, marca, modelo, anio, tipo,
                propio_o_alquilado, placa, serie, valor_compra, moneda,
                fecha_compra, soat_vence, revision_tecnica_vence, observaciones)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
               ON CONFLICT (codigo) DO UPDATE SET
                 nombre = EXCLUDED.nombre,
                 marca = EXCLUDED.marca,
                 modelo = EXCLUDED.modelo,
                 anio = EXCLUDED.anio,
                 tipo = EXCLUDED.tipo,
                 propio_o_alquilado = EXCLUDED.propio_o_alquilado,
                 placa = EXCLUDED.placa,
                 serie = EXCLUDED.serie,
                 valor_compra = EXCLUDED.valor_compra,
                 moneda = EXCLUDED.moneda,
                 fecha_compra = EXCLUDED.fecha_compra,
                 soat_vence = EXCLUDED.soat_vence,
                 revision_tecnica_vence = EXCLUDED.revision_tecnica_vence,
                 observaciones = EXCLUDED.observaciones,
                 actualizado_en = NOW()
               RETURNING id""",
            (codigo, nombre, marca, modelo, anio, tipo,
             propio_o_alquilado, placa, serie, valor_compra, moneda,
             fecha_compra, soat_vence, revision_tecnica_vence, observaciones)
        )
        return r.fetchone()['id']


def actualizar_equipo(codigo: str, **campos) -> bool:
    """Actualiza campos de un equipo. Solo campos del catálogo (no asignaciones)."""
    permitidos = {'nombre', 'marca', 'modelo', 'anio', 'tipo',
                  'propio_o_alquilado', 'estado_global', 'placa', 'serie',
                  'valor_compra', 'moneda', 'fecha_compra',
                  'soat_vence', 'revision_tecnica_vence', 'observaciones'}
    sets = {k: v for k, v in campos.items() if k in permitidos}
    if not sets:
        return False
    cols_sql = ', '.join(f"{k} = %s" for k in sets) + ", actualizado_en = NOW()"
    with get_conn() as conn:
        r = conn.execute(
            f"UPDATE flota_catalogo SET {cols_sql} WHERE codigo = %s",
            tuple(list(sets.values()) + [codigo])
        )
        return r.rowcount > 0


def get_equipo(codigo: str) -> Optional[dict]:
    """Devuelve catálogo + asignación activa actual (si la hay)."""
    with get_conn() as conn:
        r = conn.execute(
            """SELECT c.*,
                      a.proyecto_id as asignado_proyecto_id,
                      p.nombre as asignado_proyecto_nombre,
                      a.fecha_desde as asignado_desde,
                      a.tarifa_dia
               FROM flota_catalogo c
               LEFT JOIN flota_asignaciones a
                  ON a.equipo_id = c.id AND a.fecha_hasta IS NULL
               LEFT JOIN proyectos p ON p.id = a.proyecto_id
               WHERE c.codigo = %s""",
            (codigo,)
        ).fetchone()
    return dict(r) if r else None


def listar_equipos(
    *,
    tipo: Optional[str] = None,
    estado: Optional[str] = None,
    proyecto_id: Optional[int] = None,
) -> List[dict]:
    """Lista del catálogo. Filtros opcionales.

    Si proyecto_id está dado, retorna solo equipos asignados ACTIVAMENTE
    a ese proyecto.
    """
    where = ["1=1"]
    params: list = []
    if tipo:
        where.append("c.tipo = %s")
        params.append(tipo)
    if estado:
        where.append("c.estado_global = %s")
        params.append(estado)
    if proyecto_id:
        where.append("""EXISTS (
            SELECT 1 FROM flota_asignaciones a
            WHERE a.equipo_id = c.id
              AND a.proyecto_id = %s
              AND a.fecha_hasta IS NULL
        )""")
        params.append(proyecto_id)
    sql = f"""
        SELECT c.*,
               (SELECT p.nombre FROM flota_asignaciones a
                INNER JOIN proyectos p ON p.id = a.proyecto_id
                WHERE a.equipo_id = c.id AND a.fecha_hasta IS NULL
                LIMIT 1) AS proyecto_actual
        FROM flota_catalogo c
        WHERE {' AND '.join(where)}
        ORDER BY c.codigo
    """
    with get_conn() as conn:
        rows = conn.execute(sql, tuple(params)).fetchall()
    return [dict(r) for r in rows]


def asignar_equipo(
    equipo_id: int,
    proyecto_id: int,
    *,
    fecha_desde: Optional[str] = None,
    tarifa_dia: Optional[float] = None,
    moneda: str = 'PEN',
    observaciones: Optional[str] = None,
    creado_por: Optional[int] = None,
) -> int:
    """Crea nueva asignación equipo→proyecto. NO cierra existentes -
    para mover entre proyectos usar rotar_equipo()."""
    with get_conn() as conn:
        r = conn.execute(
            """INSERT INTO flota_asignaciones
               (equipo_id, proyecto_id, fecha_desde, tarifa_dia,
                moneda, observaciones, creado_por)
               VALUES (%s, %s, COALESCE(%s, CURRENT_DATE), %s, %s, %s, %s)
               RETURNING id""",
            (equipo_id, proyecto_id, fecha_desde, tarifa_dia,
             moneda, observaciones, creado_por)
        )
        return r.fetchone()['id']


def cerrar_asignacion_equipo(asignacion_id: int, fecha_hasta: Optional[str] = None) -> bool:
    with get_conn() as conn:
        r = conn.execute(
            """UPDATE flota_asignaciones
               SET fecha_hasta = COALESCE(%s, CURRENT_DATE)
               WHERE id = %s AND fecha_hasta IS NULL""",
            (fecha_hasta, asignacion_id)
        )
        return r.rowcount > 0


def rotar_equipo(
    equipo_id: int,
    proyecto_origen_id: int,
    proyecto_destino_id: int,
    *,
    fecha_cambio: Optional[str] = None,
    nueva_tarifa_dia: Optional[float] = None,
    moneda: str = 'PEN',
    observaciones: Optional[str] = None,
    creado_por: Optional[int] = None,
) -> dict:
    """Atomico: cierra asignación activa en origen + abre nueva en destino."""
    with get_conn() as conn:
        r_close = conn.execute(
            """UPDATE flota_asignaciones
               SET fecha_hasta = COALESCE(%s, CURRENT_DATE)
               WHERE equipo_id = %s AND proyecto_id = %s
                 AND fecha_hasta IS NULL
               RETURNING id""",
            (fecha_cambio, equipo_id, proyecto_origen_id)
        )
        cerradas = [row['id'] for row in r_close.fetchall()]

        r_open = conn.execute(
            """INSERT INTO flota_asignaciones
               (equipo_id, proyecto_id, fecha_desde, tarifa_dia,
                moneda, observaciones, creado_por)
               VALUES (%s, %s, COALESCE(%s, CURRENT_DATE), %s, %s, %s, %s)
               RETURNING id""",
            (equipo_id, proyecto_destino_id, fecha_cambio, nueva_tarifa_dia,
             moneda, observaciones, creado_por)
        )
        return {
            'cerradas_ids': cerradas,
            'abierta_id': r_open.fetchone()['id'],
        }


def listar_asignaciones_equipo(
    equipo_id: int,
    *,
    incluir_historico: bool = False,
) -> List[dict]:
    """Historico de asignaciones de un equipo."""
    sql = """
        SELECT a.*, p.nombre as proyecto_nombre, p.codigo as proyecto_codigo
        FROM flota_asignaciones a
        INNER JOIN proyectos p ON p.id = a.proyecto_id
        WHERE a.equipo_id = %s
    """
    if not incluir_historico:
        sql += " AND a.fecha_hasta IS NULL"
    sql += " ORDER BY a.fecha_desde DESC"
    with get_conn() as conn:
        rows = conn.execute(sql, (equipo_id,)).fetchall()
    return [dict(r) for r in rows]
