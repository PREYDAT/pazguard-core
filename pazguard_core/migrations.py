"""Migraciones idempotentes del schema de pazguard-core.

Invocar al iniciar cualquier sistema consumidor (o ejecutar manualmente):

    from pazguard_core import migrations
    migrations.run()
"""
import logging
from pazguard_core.db import get_conn

logger = logging.getLogger(__name__)


SCHEMA_SQL = [
    # ── proyectos ───────────────────────────────────────────────
    """
    CREATE TABLE IF NOT EXISTS proyectos (
        id              SERIAL PRIMARY KEY,
        codigo          TEXT NOT NULL UNIQUE,
        nombre          TEXT NOT NULL,
        tipo_indole     TEXT NOT NULL,
        moneda_base     TEXT NOT NULL DEFAULT 'PEN',
        fecha_inicio    DATE,
        fecha_fin       DATE,
        color_principal TEXT DEFAULT '#10B981',
        color_secundario TEXT DEFAULT '#059669',
        logo_url        TEXT,
        notas           TEXT,
        activo          BOOLEAN NOT NULL DEFAULT TRUE,
        con_contabilidad_detallada BOOLEAN NOT NULL DEFAULT FALSE,
        con_tributario_peru BOOLEAN NOT NULL DEFAULT TRUE,
        creado_en       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        creado_por      INTEGER
    )
    """,

    # ── proyecto_cuentas (cuentas dinámicas por proyecto: OFICINA_CENTRAL, CONTRATO_CLIENTE, etc.) ────
    """
    CREATE TABLE IF NOT EXISTS proyecto_cuentas (
        id              SERIAL PRIMARY KEY,
        proyecto_id     INTEGER NOT NULL REFERENCES proyectos(id) ON DELETE CASCADE,
        codigo          TEXT NOT NULL,
        nombre          TEXT NOT NULL,
        rol_cuenta      TEXT NOT NULL DEFAULT 'otro',
        color           TEXT,
        orden           INTEGER NOT NULL DEFAULT 0,
        activo          BOOLEAN NOT NULL DEFAULT TRUE,
        UNIQUE (proyecto_id, codigo)
    )
    """,

    # ── proyecto_categorias (reemplaza las 6 de minería hardcoded) ─
    """
    CREATE TABLE IF NOT EXISTS proyecto_categorias (
        id              SERIAL PRIMARY KEY,
        proyecto_id     INTEGER NOT NULL REFERENCES proyectos(id) ON DELETE CASCADE,
        nombre          TEXT NOT NULL,
        codigo_cuenta_contable TEXT,
        cuenta_default  TEXT,
        color           TEXT,
        icono           TEXT,
        orden           INTEGER NOT NULL DEFAULT 0,
        activo          BOOLEAN NOT NULL DEFAULT TRUE,
        UNIQUE (proyecto_id, nombre)
    )
    """,

    # ── usuarios_global (SSO) ──────────────────────────────────
    """
    CREATE TABLE IF NOT EXISTS usuarios_global (
        id              SERIAL PRIMARY KEY,
        username        TEXT NOT NULL UNIQUE,
        pin_hash        TEXT NOT NULL,
        nombre_completo TEXT,
        email           TEXT,
        telegram_id     BIGINT UNIQUE,
        rol_global      TEXT NOT NULL DEFAULT 'usuario',
        activo          BOOLEAN NOT NULL DEFAULT TRUE,
        intentos_fallidos INTEGER NOT NULL DEFAULT 0,
        bloqueado_hasta TIMESTAMPTZ,
        ultimo_login    TIMESTAMPTZ,
        creado_en       TIMESTAMPTZ NOT NULL DEFAULT NOW()
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_usuarios_global_username ON usuarios_global(lower(username))",

    # ── usuario_proyecto_rol (pivot: un user puede ser admin en P1 y visor en P2) ─
    """
    CREATE TABLE IF NOT EXISTS usuario_proyecto_rol (
        usuario_id      INTEGER NOT NULL REFERENCES usuarios_global(id) ON DELETE CASCADE,
        proyecto_id     INTEGER NOT NULL REFERENCES proyectos(id) ON DELETE CASCADE,
        rol             TEXT NOT NULL,
        sistemas        TEXT[] DEFAULT NULL,  -- NULL = todos; sino lista: {facturas, ops, logistica, rrhh}
        asignado_en     TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        asignado_por    INTEGER REFERENCES usuarios_global(id),
        PRIMARY KEY (usuario_id, proyecto_id)
    )
    """,

    # ── sessions (store central de tokens — permite logout global) ──
    """
    CREATE TABLE IF NOT EXISTS sessions (
        token           TEXT PRIMARY KEY,
        usuario_id      INTEGER NOT NULL REFERENCES usuarios_global(id) ON DELETE CASCADE,
        proyecto_activo_id INTEGER REFERENCES proyectos(id),
        sistema_origen  TEXT,
        creada_en       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        expira_en       TIMESTAMPTZ NOT NULL,
        ultima_actividad TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        ip              TEXT,
        user_agent      TEXT
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_sessions_usuario ON sessions(usuario_id)",
    "CREATE INDEX IF NOT EXISTS idx_sessions_expira ON sessions(expira_en)",

    # ── plantillas_proyecto (cuentas + categorías por índole) ─
    """
    CREATE TABLE IF NOT EXISTS plantillas_proyecto (
        id              SERIAL PRIMARY KEY,
        codigo          TEXT NOT NULL UNIQUE,
        nombre          TEXT NOT NULL,
        tipo_indole     TEXT NOT NULL,
        cuentas_json    JSONB NOT NULL,
        categorias_json JSONB NOT NULL,
        descripcion     TEXT
    )
    """,

    # ── audit_log central del core ─────────────────────────────
    """
    CREATE TABLE IF NOT EXISTS audit_log (
        id              BIGSERIAL PRIMARY KEY,
        fecha           TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        usuario_id      INTEGER REFERENCES usuarios_global(id) ON DELETE SET NULL,
        usuario_username TEXT,  -- snapshot por si se borra el user
        proyecto_id     INTEGER REFERENCES proyectos(id) ON DELETE SET NULL,
        sistema         TEXT,
        accion          TEXT NOT NULL,
        detalle         TEXT,
        ip              TEXT
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_audit_fecha ON audit_log(fecha DESC)",
    "CREATE INDEX IF NOT EXISTS idx_audit_usuario ON audit_log(usuario_id, fecha DESC)",

    # FIX audit pasada 3 CRITICO N2: pin_rotated_at para invalidar sesiones
    # viejas tras cambio de PIN. Si admin cambia PIN, validate_session
    # rechaza tokens emitidos antes de la rotacion (antes seguian validos
    # 12h dejando ventana para atacante con PIN comprometido).
    "ALTER TABLE usuarios_global ADD COLUMN IF NOT EXISTS pin_rotated_at TIMESTAMPTZ",

    # ═════════════════════════════════════════════════════════════════
    # FASE 2 — SCHEMA MULTI-TENANT (lote 87)
    # Modelo conceptual: 3 capas (Persona + Empleado + Asignacion)
    # Ver AUDITORIA_PAZGUARD_SUITE/10_MODELO_CONCEPTUAL_MULTI_PROYECTO.md
    # ═════════════════════════════════════════════════════════════════

    # ── empleados_pazguard (Capa 2: datos laborales transversales) ──
    # FIX lote 92: dni es ahora PK (todo empleado tiene DNI, no todos
    # tienen cuenta usuario_global — los obreros no loguean al sistema).
    # usuario_global_id queda como vinculo OPCIONAL para empleados que
    # tambien son usuarios web (admin/supervisor).
    """
    CREATE TABLE IF NOT EXISTS empleados_pazguard (
        dni                 TEXT PRIMARY KEY,
        usuario_global_id   INTEGER REFERENCES usuarios_global(id) ON DELETE SET NULL,
        nombre_completo     TEXT NOT NULL,
        apellido_paterno    TEXT,
        apellido_materno    TEXT,
        nombres             TEXT,
        tipo_documento      TEXT DEFAULT 'DNI',  -- DNI | CE | PASAPORTE
        fecha_nacimiento    DATE,
        sexo                TEXT,  -- M | F
        nacionalidad        TEXT DEFAULT 'PE',
        telefono            TEXT,
        email               TEXT,
        direccion           TEXT,
        fecha_ingreso       DATE,
        fecha_salida        DATE,  -- NULL = activo
        cargo_base          TEXT,
        categoria           TEXT,
        contrato_tipo       TEXT,  -- INDEFINIDO | PLAZO_FIJO | OBRA | LOCADOR
        regimen_laboral     TEXT,  -- GENERAL | MYPE | AGRARIO | CONSTRUCCION_CIVIL | LOCADOR
        remuneracion_base   NUMERIC(12,2),
        tipo_remuneracion   TEXT DEFAULT 'mensual',  -- mensual | jornal | comision
        moneda              TEXT DEFAULT 'PEN',
        afp_codigo          TEXT,  -- HABITAT | INTEGRA | PRIMA | PROFUTURO | ONP
        afp_cuspp           TEXT,
        afp_tipo_comision   TEXT,  -- FLUJO | MIXTA
        sistema_pensiones   TEXT,  -- AFP | ONP | SIN
        eps_codigo          TEXT,
        banco_haberes       TEXT,
        cuenta_haberes      TEXT,
        cci_haberes         TEXT,
        cuenta_cts_banco    TEXT,
        cuenta_cts_numero   TEXT,
        ciclo_trabajo       TEXT,  -- 20x10 | 14x7 | normal | etc
        foto_url            TEXT,
        observaciones       TEXT,
        creado_en           TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        actualizado_en      TIMESTAMPTZ NOT NULL DEFAULT NOW()
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_empleados_usuario ON empleados_pazguard(usuario_global_id) WHERE usuario_global_id IS NOT NULL",
    "CREATE INDEX IF NOT EXISTS idx_empleados_activo ON empleados_pazguard(dni) WHERE fecha_salida IS NULL",
    "CREATE INDEX IF NOT EXISTS idx_empleados_regimen ON empleados_pazguard(regimen_laboral) WHERE fecha_salida IS NULL",

    # ── empleado_proyecto_asignacion (obreros ↔ proyecto) ──
    # asignaciones_proyecto es para USUARIOS WEB (rol_en_proyecto con SSO).
    # Esta tabla es para OBREROS/EMPLEADOS de planilla que no necesariamente
    # loguean al sistema. Una persona puede estar en AMBAS si es admin web
    # Y aparece en planilla.
    """
    CREATE TABLE IF NOT EXISTS empleado_proyecto_asignacion (
        id                  SERIAL PRIMARY KEY,
        dni                 TEXT NOT NULL REFERENCES empleados_pazguard(dni) ON DELETE CASCADE,
        proyecto_id         INTEGER NOT NULL REFERENCES proyectos(id) ON DELETE CASCADE,
        cargo_en_proyecto   TEXT,  -- el cargo puede cambiar entre proyectos
        fecha_desde         DATE NOT NULL DEFAULT CURRENT_DATE,
        fecha_hasta         DATE,  -- NULL = activa
        tarifa_aplicada     NUMERIC(12,2),  -- override de remuneracion_base si difiere
        guardia             TEXT,  -- A, B, C (turnos)
        observaciones       TEXT,
        creado_en           TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        creado_por          INTEGER REFERENCES usuarios_global(id)
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_emp_proy_dni_activa ON empleado_proyecto_asignacion(dni) WHERE fecha_hasta IS NULL",
    "CREATE INDEX IF NOT EXISTS idx_emp_proy_proyecto_activa ON empleado_proyecto_asignacion(proyecto_id) WHERE fecha_hasta IS NULL",

    # ── asignaciones_proyecto (Capa 3: pivot N:M con rol+dedicacion+fechas) ──
    # Permite que 1 persona este en N proyectos a la vez con roles distintos.
    # Rota: cerrar fila vieja con fecha_hasta + abrir nueva.
    """
    CREATE TABLE IF NOT EXISTS asignaciones_proyecto (
        id                  SERIAL PRIMARY KEY,
        usuario_global_id   INTEGER NOT NULL REFERENCES usuarios_global(id) ON DELETE CASCADE,
        proyecto_id         INTEGER NOT NULL REFERENCES proyectos(id) ON DELETE CASCADE,
        rol_en_proyecto     TEXT NOT NULL,  -- admin | supervisor | contador | operador | visor | mecanico
        fecha_desde         DATE NOT NULL DEFAULT CURRENT_DATE,
        fecha_hasta         DATE,  -- NULL = activa
        porcentaje_dedicacion INTEGER NOT NULL DEFAULT 100 CHECK (porcentaje_dedicacion BETWEEN 1 AND 100),
        observaciones       TEXT,
        creado_en           TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        creado_por          INTEGER REFERENCES usuarios_global(id)
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_asig_usuario_activa ON asignaciones_proyecto(usuario_global_id) WHERE fecha_hasta IS NULL",
    "CREATE INDEX IF NOT EXISTS idx_asig_proyecto_activa ON asignaciones_proyecto(proyecto_id) WHERE fecha_hasta IS NULL",
    "CREATE INDEX IF NOT EXISTS idx_asig_usuario_proyecto ON asignaciones_proyecto(usuario_global_id, proyecto_id, fecha_desde DESC)",

    # ── flota_catalogo (transversal: equipos PAZGUARD, no por proyecto) ──
    """
    CREATE TABLE IF NOT EXISTS flota_catalogo (
        id                  SERIAL PRIMARY KEY,
        codigo              TEXT NOT NULL UNIQUE,
        nombre              TEXT NOT NULL,
        marca               TEXT,
        modelo              TEXT,
        anio                INTEGER,
        tipo                TEXT,  -- jumbo | scoop | camion | camioneta | grupo_electrogeno | etc
        propio_o_alquilado  TEXT NOT NULL DEFAULT 'PROPIO',  -- PROPIO | ALQUILADO
        estado_global       TEXT NOT NULL DEFAULT 'OPERATIVO',  -- OPERATIVO | MTTO | BAJA
        placa               TEXT,
        serie               TEXT,
        valor_compra        NUMERIC(14,2),
        moneda              TEXT DEFAULT 'USD',
        fecha_compra        DATE,
        soat_vence          DATE,
        revision_tecnica_vence DATE,
        observaciones       TEXT,
        creado_en           TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        actualizado_en      TIMESTAMPTZ NOT NULL DEFAULT NOW()
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_flota_codigo ON flota_catalogo(codigo)",
    "CREATE INDEX IF NOT EXISTS idx_flota_tipo ON flota_catalogo(tipo)",

    # ── flota_asignaciones (idem RRHH: 1 equipo asignado a 1 proyecto con fechas) ──
    """
    CREATE TABLE IF NOT EXISTS flota_asignaciones (
        id                  SERIAL PRIMARY KEY,
        equipo_id           INTEGER NOT NULL REFERENCES flota_catalogo(id) ON DELETE CASCADE,
        proyecto_id         INTEGER NOT NULL REFERENCES proyectos(id) ON DELETE CASCADE,
        ubicacion_id        INTEGER,  -- FK a ubicaciones (puede ser NULL)
        fecha_desde         DATE NOT NULL DEFAULT CURRENT_DATE,
        fecha_hasta         DATE,  -- NULL = activa
        tarifa_dia          NUMERIC(10,2),  -- solo si alquilado
        moneda              TEXT DEFAULT 'PEN',
        observaciones       TEXT,
        creado_en           TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        creado_por          INTEGER REFERENCES usuarios_global(id)
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_flota_asig_equipo_activa ON flota_asignaciones(equipo_id) WHERE fecha_hasta IS NULL",
    "CREATE INDEX IF NOT EXISTS idx_flota_asig_proyecto_activa ON flota_asignaciones(proyecto_id) WHERE fecha_hasta IS NULL",

    # ── ubicaciones (arbol jerarquico: PROYECTO > SITIO > UBICACION > ACTIVIDAD) ──
    # Usado por logistica para asignar items/movimientos a cualquier nivel.
    """
    CREATE TABLE IF NOT EXISTS ubicaciones (
        id                  SERIAL PRIMARY KEY,
        proyecto_id         INTEGER NOT NULL REFERENCES proyectos(id) ON DELETE CASCADE,
        parent_id           INTEGER REFERENCES ubicaciones(id) ON DELETE CASCADE,
        tipo                TEXT NOT NULL CHECK (tipo IN ('PROYECTO', 'SITIO', 'UBICACION', 'ACTIVIDAD')),
        codigo              TEXT NOT NULL,
        nombre              TEXT NOT NULL,
        descripcion         TEXT,
        activo              BOOLEAN NOT NULL DEFAULT TRUE,
        creado_en           TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        UNIQUE(proyecto_id, codigo)
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_ubicaciones_proyecto ON ubicaciones(proyecto_id, tipo)",
    "CREATE INDEX IF NOT EXISTS idx_ubicaciones_parent ON ubicaciones(parent_id)",

    # Lote 100 C1 CRITICO - SSO handover tokens one-time-use.
    # Antes: hub pasaba el session token directo en ?kt= -> reusable 12h,
    # quedaba en history/logs/Sentry. Ahora: hub genera un handover token
    # efimero (60s TTL, one-time-use) -> el satelite lo consume y crea su
    # propia sesion local. Si alguien captura el ?kt= via referer/screen
    # share, ya esta consumido o expirado.
    """
    CREATE TABLE IF NOT EXISTS sso_handover_tokens (
        token               TEXT PRIMARY KEY,
        usuario_id          INTEGER NOT NULL REFERENCES usuarios_global(id) ON DELETE CASCADE,
        sistema_destino     TEXT NOT NULL,
        proyecto_activo_id  INTEGER REFERENCES proyectos(id) ON DELETE SET NULL,
        expira_en           TIMESTAMPTZ NOT NULL,
        consumido_en        TIMESTAMPTZ,
        ip_origen           TEXT,
        creado_en           TIMESTAMPTZ NOT NULL DEFAULT NOW()
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_handover_expira ON sso_handover_tokens(expira_en)",
    "CREATE INDEX IF NOT EXISTS idx_handover_usuario ON sso_handover_tokens(usuario_id)",
]


def run():
    """Ejecuta las migraciones idempotentes. Segura de correr N veces.

    Usa statement_timeout de 5s — si CREATE TABLE IF NOT EXISTS se queda
    esperando un lock (ej. transacción zombie de un deploy anterior),
    aborta y NO bloquea el startup indefinidamente.
    """
    # FIX lote 87: cada statement en su propia conn/tx. Antes UNA conn
    # para todos los stmts: cuando uno fallaba, Postgres marcaba la tx
    # como aborted y "current transaction is aborted, commands ignored
    # until end of transaction block" -> TODOS los siguientes statements
    # quedaban silenciosamente sin aplicar. Bug encontrado al deployar
    # las tablas multi-tenant: solo se creo la primera. Tambien tracking
    # de exito/fallo para debug.
    aplicados = 0
    fallidos = 0
    for stmt in SCHEMA_SQL:
        try:
            with get_conn() as conn:
                conn.execute("SET LOCAL statement_timeout = '5s'")
                conn.execute("SET LOCAL lock_timeout = '3s'")
                conn.execute(stmt)
            aplicados += 1
        except Exception as e:
            fallidos += 1
            # Log con suficiente contexto para debug. DDL es idempotente
            # asi que un fail tipicamente significa que ya existe (OK) o
            # que hay schema drift (no OK, requiere investigar).
            preview = ' '.join(stmt.split())[:120]
            logger.warning(
                f"pazguard_core migration stmt fallo: {e} | stmt={preview}"
            )
    logger.info(
        f"pazguard_core: migraciones aplicadas (ok={aplicados} fail={fallidos}/"
        f"{len(SCHEMA_SQL)})"
    )


def reset_dangerous():
    """⚠️ Elimina TODAS las tablas del core. Solo para tests/desarrollo."""
    with get_conn() as conn:
        conn.execute("""
            DROP TABLE IF EXISTS audit_log, sessions, usuario_proyecto_rol,
                                 proyecto_categorias, proyecto_cuentas,
                                 plantillas_proyecto, usuarios_global, proyectos CASCADE
        """)
        conn.commit()
    logger.warning("pazguard_core: TABLAS ELIMINADAS (reset_dangerous)")
