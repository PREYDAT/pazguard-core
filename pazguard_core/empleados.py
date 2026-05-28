"""Helpers para empleados_pazguard + empleado_proyecto_asignacion.

Modelo: el empleado se identifica por DNI (PK). Puede o no tener cuenta
usuario_global (los obreros tipicamente NO loguean al sistema web; los
admin/supervisor sí). Las asignaciones a proyecto van en una tabla
aparte (empleado_proyecto_asignacion) para que un mismo DNI pueda
rotar entre proyectos con historial.

Ver: AUDITORIA_PAZGUARD_SUITE/10_MODELO_CONCEPTUAL_MULTI_PROYECTO.md §2.
"""
from __future__ import annotations

from typing import Optional, List

from .db import get_conn


def upsert_empleado(
    dni: str,
    nombre_completo: str,
    *,
    apellido_paterno: Optional[str] = None,
    apellido_materno: Optional[str] = None,
    nombres: Optional[str] = None,
    tipo_documento: str = 'DNI',
    fecha_nacimiento: Optional[str] = None,
    sexo: Optional[str] = None,
    nacionalidad: str = 'PE',
    telefono: Optional[str] = None,
    email: Optional[str] = None,
    direccion: Optional[str] = None,
    fecha_ingreso: Optional[str] = None,
    cargo_base: Optional[str] = None,
    categoria: Optional[str] = None,
    contrato_tipo: Optional[str] = None,
    regimen_laboral: Optional[str] = None,
    remuneracion_base: Optional[float] = None,
    tipo_remuneracion: str = 'mensual',
    moneda: str = 'PEN',
    afp_codigo: Optional[str] = None,
    afp_cuspp: Optional[str] = None,
    afp_tipo_comision: Optional[str] = None,
    sistema_pensiones: Optional[str] = None,
    eps_codigo: Optional[str] = None,
    banco_haberes: Optional[str] = None,
    cuenta_haberes: Optional[str] = None,
    cci_haberes: Optional[str] = None,
    cuenta_cts_banco: Optional[str] = None,
    cuenta_cts_numero: Optional[str] = None,
    ciclo_trabajo: Optional[str] = None,
    foto_url: Optional[str] = None,
    observaciones: Optional[str] = None,
    usuario_global_id: Optional[int] = None,
) -> str:
    """UPSERT empleado por DNI. Retorna el DNI."""
    if not dni or not nombre_completo:
        raise ValueError("dni y nombre_completo son obligatorios")
    with get_conn() as conn:
        conn.execute("""
            INSERT INTO empleados_pazguard
            (dni, usuario_global_id, nombre_completo, apellido_paterno,
             apellido_materno, nombres, tipo_documento, fecha_nacimiento,
             sexo, nacionalidad, telefono, email, direccion, fecha_ingreso,
             cargo_base, categoria, contrato_tipo, regimen_laboral,
             remuneracion_base, tipo_remuneracion, moneda, afp_codigo,
             afp_cuspp, afp_tipo_comision, sistema_pensiones, eps_codigo,
             banco_haberes, cuenta_haberes, cci_haberes,
             cuenta_cts_banco, cuenta_cts_numero, ciclo_trabajo,
             foto_url, observaciones)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,
                    %s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
            ON CONFLICT (dni) DO UPDATE SET
                usuario_global_id = COALESCE(EXCLUDED.usuario_global_id, empleados_pazguard.usuario_global_id),
                nombre_completo = EXCLUDED.nombre_completo,
                apellido_paterno = COALESCE(EXCLUDED.apellido_paterno, empleados_pazguard.apellido_paterno),
                apellido_materno = COALESCE(EXCLUDED.apellido_materno, empleados_pazguard.apellido_materno),
                nombres = COALESCE(EXCLUDED.nombres, empleados_pazguard.nombres),
                cargo_base = COALESCE(EXCLUDED.cargo_base, empleados_pazguard.cargo_base),
                categoria = COALESCE(EXCLUDED.categoria, empleados_pazguard.categoria),
                regimen_laboral = COALESCE(EXCLUDED.regimen_laboral, empleados_pazguard.regimen_laboral),
                remuneracion_base = COALESCE(EXCLUDED.remuneracion_base, empleados_pazguard.remuneracion_base),
                actualizado_en = NOW()
        """, (dni, usuario_global_id, nombre_completo, apellido_paterno,
              apellido_materno, nombres, tipo_documento, fecha_nacimiento,
              sexo, nacionalidad, telefono, email, direccion, fecha_ingreso,
              cargo_base, categoria, contrato_tipo, regimen_laboral,
              remuneracion_base, tipo_remuneracion, moneda, afp_codigo,
              afp_cuspp, afp_tipo_comision, sistema_pensiones, eps_codigo,
              banco_haberes, cuenta_haberes, cci_haberes,
              cuenta_cts_banco, cuenta_cts_numero, ciclo_trabajo,
              foto_url, observaciones))
    return dni


def cesar_empleado(dni: str, fecha_salida: Optional[str] = None) -> bool:
    with get_conn() as conn:
        r = conn.execute(
            "UPDATE empleados_pazguard SET fecha_salida = COALESCE(%s, CURRENT_DATE), "
            "actualizado_en = NOW() WHERE dni = %s",
            (fecha_salida, dni)
        )
        return r.rowcount > 0


def get_empleado(dni: str) -> Optional[dict]:
    with get_conn() as conn:
        r = conn.execute(
            "SELECT * FROM empleados_pazguard WHERE dni = %s", (dni,)
        ).fetchone()
    return dict(r) if r else None


def listar_empleados_activos(*, regimen: Optional[str] = None) -> List[dict]:
    sql = "SELECT * FROM empleados_pazguard WHERE fecha_salida IS NULL"
    params: list = []
    if regimen:
        sql += " AND regimen_laboral = %s"
        params.append(regimen)
    sql += " ORDER BY nombre_completo"
    with get_conn() as conn:
        rows = conn.execute(sql, tuple(params)).fetchall()
    return [dict(r) for r in rows]


def listar_empleados_por_proyecto(proyecto_id: int) -> List[dict]:
    """Empleados con asignacion activa al proyecto."""
    with get_conn() as conn:
        rows = conn.execute(
            """SELECT e.*, epa.cargo_en_proyecto, epa.fecha_desde,
                      epa.tarifa_aplicada, epa.guardia
               FROM empleados_pazguard e
               INNER JOIN empleado_proyecto_asignacion epa
                  ON epa.dni = e.dni AND epa.proyecto_id = %s
                  AND epa.fecha_hasta IS NULL
               WHERE e.fecha_salida IS NULL
               ORDER BY e.nombre_completo""",
            (proyecto_id,)
        ).fetchall()
    return [dict(r) for r in rows]


# ── Asignaciones empleado ↔ proyecto ──────────────────────────

def asignar_empleado_a_proyecto(
    dni: str,
    proyecto_id: int,
    *,
    cargo_en_proyecto: Optional[str] = None,
    fecha_desde: Optional[str] = None,
    tarifa_aplicada: Optional[float] = None,
    guardia: Optional[str] = None,
    observaciones: Optional[str] = None,
    creado_por: Optional[int] = None,
) -> int:
    with get_conn() as conn:
        r = conn.execute(
            """INSERT INTO empleado_proyecto_asignacion
               (dni, proyecto_id, cargo_en_proyecto, fecha_desde,
                tarifa_aplicada, guardia, observaciones, creado_por)
               VALUES (%s, %s, %s, COALESCE(%s, CURRENT_DATE), %s, %s, %s, %s)
               RETURNING id""",
            (dni, proyecto_id, cargo_en_proyecto, fecha_desde,
             tarifa_aplicada, guardia, observaciones, creado_por)
        )
        return r.fetchone()['id']


def cerrar_asignacion_empleado(asignacion_id: int, fecha_hasta: Optional[str] = None) -> bool:
    with get_conn() as conn:
        r = conn.execute(
            """UPDATE empleado_proyecto_asignacion
               SET fecha_hasta = COALESCE(%s, CURRENT_DATE)
               WHERE id = %s AND fecha_hasta IS NULL""",
            (fecha_hasta, asignacion_id)
        )
        return r.rowcount > 0


def rotar_empleado(
    dni: str,
    proyecto_origen_id: int,
    proyecto_destino_id: int,
    *,
    nuevo_cargo: Optional[str] = None,
    fecha_cambio: Optional[str] = None,
    nueva_tarifa: Optional[float] = None,
    observaciones: Optional[str] = None,
    creado_por: Optional[int] = None,
) -> dict:
    with get_conn() as conn:
        r_close = conn.execute(
            """UPDATE empleado_proyecto_asignacion
               SET fecha_hasta = COALESCE(%s, CURRENT_DATE)
               WHERE dni = %s AND proyecto_id = %s AND fecha_hasta IS NULL
               RETURNING id""",
            (fecha_cambio, dni, proyecto_origen_id)
        )
        cerradas = [row['id'] for row in r_close.fetchall()]

        r_open = conn.execute(
            """INSERT INTO empleado_proyecto_asignacion
               (dni, proyecto_id, cargo_en_proyecto, fecha_desde,
                tarifa_aplicada, observaciones, creado_por)
               VALUES (%s, %s, %s, COALESCE(%s, CURRENT_DATE), %s, %s, %s)
               RETURNING id""",
            (dni, proyecto_destino_id, nuevo_cargo, fecha_cambio,
             nueva_tarifa, observaciones, creado_por)
        )
        return {
            'cerradas_ids': cerradas,
            'abierta_id': r_open.fetchone()['id'],
        }
