"""Seed inicial: aplica migraciones + siembra plantillas + crea proyecto PAZGUARD_INTERNO + usuario admin.

Ejecutar UNA VEZ tras crear la BD Postgres:
    python -m scripts.seed_inicial

Es idempotente: correrlo N veces no duplica datos.

NOTA SEGURIDAD: el usuario admin 'jony' se crea con PIN inicial '248137'.
CAMBIARLO INMEDIATAMENTE despues del primer login en /admin/usuarios.
"""
import logging
import sys

from pazguard_core import migrations, templates, projects, auth
from pazguard_core.db import get_conn, ping

logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
log = logging.getLogger('seed')


PIN_INICIAL_JONY = '248137'
USERNAME_JONY = 'jony'
NOMBRE_JONY = 'Jony Paz Rosales'
EMAIL_JONY = 'jpazrosales17@gmail.com'

PROYECTO_CODIGO = 'PAZGUARD_INTERNO'
PROYECTO_NOMBRE = 'PAZGUARD Operacion Interna'
PROYECTO_PLANTILLA = 'seguridad_privada'


def main():
    log.info("1/5 — Ping a Postgres")
    if not ping():
        log.error("FALLO: no se pudo conectar. Revisa DATABASE_URL")
        sys.exit(1)

    log.info("2/5 — Aplicando migraciones (crea tablas si no existen)")
    migrations.run()

    log.info("3/5 — Sembrando plantillas de proyecto (incluida seguridad_privada)")
    templates.seed_plantillas()

    log.info(f"4/5 — Creando proyecto inicial '{PROYECTO_CODIGO}' si no existe")
    with get_conn() as conn:
        existente = conn.execute(
            "SELECT id FROM proyectos WHERE codigo = %s", (PROYECTO_CODIGO,)
        ).fetchone()
    if existente:
        log.info(f"  ✓ Proyecto {PROYECTO_CODIGO} ya existe con id={existente['id']}")
        proyecto_id = existente['id']
    else:
        proyecto_id = projects.crear_proyecto(
            codigo=PROYECTO_CODIGO,
            nombre=PROYECTO_NOMBRE,
            tipo_indole='seguridad_privada',
            plantilla=PROYECTO_PLANTILLA,
            color_principal='#1A3C6B',
            color_secundario='#5B2C6F',
            notas='Proyecto inicial PAZGUARD SECURITY SAC. '
                  'Plantilla seguridad_privada con cuentas OFICINA_CENTRAL y CONTRATO_CLIENTE.',
        )
        log.info(f"  ✓ Proyecto {PROYECTO_CODIGO} creado id={proyecto_id}")

    log.info(f"5/5 — Creando usuario admin global '{USERNAME_JONY}' si no existe")
    with get_conn() as conn:
        existente_user = conn.execute(
            "SELECT id FROM usuarios_global WHERE lower(username) = lower(%s)",
            (USERNAME_JONY,)
        ).fetchone()
        if existente_user:
            usuario_id = existente_user['id']
            log.info(f"  ✓ Usuario '{USERNAME_JONY}' ya existe con id={usuario_id}")
        else:
            pin_hash = auth.hash_pin(PIN_INICIAL_JONY)
            row = conn.execute(
                """INSERT INTO usuarios_global
                       (username, pin_hash, nombre_completo, email, rol_global, activo)
                   VALUES (%s, %s, %s, %s, 'admin', TRUE)
                   RETURNING id""",
                (USERNAME_JONY, pin_hash, NOMBRE_JONY, EMAIL_JONY)
            ).fetchone()
            usuario_id = row['id']
            log.info(f"  ✓ Usuario '{USERNAME_JONY}' creado id={usuario_id} (PIN inicial: {PIN_INICIAL_JONY})")

    # Asignacion rol admin en proyecto inicial (via usuario_proyecto_rol)
    projects.asignar_usuario(
        usuario_id=usuario_id,
        proyecto_id=proyecto_id,
        rol='admin',
        sistemas=None,  # NULL = todos los sistemas
        asignado_por=usuario_id,
    )
    log.info(f"  ✓ Usuario '{USERNAME_JONY}' asignado como admin en proyecto {PROYECTO_CODIGO}")

    # Resumen
    with get_conn() as conn:
        n_proy = conn.execute("SELECT COUNT(*) AS n FROM proyectos").fetchone()['n']
        n_user = conn.execute("SELECT COUNT(*) AS n FROM usuarios_global").fetchone()['n']
        n_cuen = conn.execute("SELECT COUNT(*) AS n FROM proyecto_cuentas").fetchone()['n']
        n_cat = conn.execute("SELECT COUNT(*) AS n FROM proyecto_categorias").fetchone()['n']
        n_plt = conn.execute("SELECT COUNT(*) AS n FROM plantillas_proyecto").fetchone()['n']
    log.info("═══ RESUMEN ═══")
    log.info(f"  Proyectos: {n_proy}")
    log.info(f"  Usuarios global: {n_user}")
    log.info(f"  Cuentas totales: {n_cuen}")
    log.info(f"  Categorías totales: {n_cat}")
    log.info(f"  Plantillas disponibles: {n_plt}")
    log.info("✅ Seed inicial completado")
    log.info("")
    log.info("┌────────────────────────────────────────────────────────────────┐")
    log.info(f"│  PIN inicial Jony: {PIN_INICIAL_JONY}                                       │")
    log.info("│  CAMBIAR INMEDIATAMENTE despues del primer login en             │")
    log.info("│  /admin/usuarios                                                │")
    log.info("└────────────────────────────────────────────────────────────────┘")


if __name__ == '__main__':
    main()
