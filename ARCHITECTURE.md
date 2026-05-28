# PAZGUARD Suite — Architecture

Documento vivo de la arquitectura de la suite PAZGUARD SECURITY S.A.C. Actualizar cuando cambien decisiones estructurales.

## Visión general

PAZGUARD Suite = **N repos independientes** que comparten identidad y proyectos vía `pazguard-core` (librería + Postgres central).

```
                    ┌─────────────────────────────────┐
                    │   PAZGUARD HUB (portal raíz)    │
                    │   pazguard-hub.railway.app      │
                    │   Login SSO + selector proy.    │
                    └────────────┬────────────────────┘
                                 │
                    ┌────────────┴────────────────────┐
                    │   pazguard-core                 │
                    │   Python lib + Postgres Railway │
                    │   tablas: proyectos, usuarios,  │
                    │   sessions, proyecto_cuentas,   │
                    │   proyecto_categorias,          │
                    │   usuario_proyecto_rol,         │
                    │   plantillas_proyecto, audit,   │
                    │   empleados, asignaciones,      │
                    │   flota, ubicaciones,           │
                    │   sso_handover_tokens           │
                    └────────────┬────────────────────┘
                                 │ pip install pazguard-core
         ┌───────────────┬───────┼───────┬───────────────┐
         ▼               ▼       ▼       ▼               ▼
   ┌──────────┐   ┌──────────┐ ┌────────┐ ┌──────────┐ ┌────────┐
   │ Facturas │   │   Ops    │ │ Logist │ │  RRHH    │ │ (más)  │
   │ (SQLite) │   │ (SQLite) │ │ (SQL)  │ │ (SQLite) │ │        │
   └──────────┘   └──────────┘ └────────┘ └──────────┘ └────────┘
```

## Principios

1. **Una sola identidad** — usuarios en `usuarios_global`, sesión cross-sistema vía cookie firmada.
2. **Multi-proyecto** — todo dato operativo lleva `proyecto_id`. Un usuario puede ser admin en P1 y visor en P2.
3. **Cada sistema mantiene su SQLite** para data operativa propia (facturas, partes, kardex, planillas). El core es para identidad + proyectos + permisos, NO data operativa.
4. **Cuentas y categorías son data**, no constantes. Cada proyecto define las suyas vía plantilla.
5. **Aislamiento por proyecto a nivel de query** — todo SELECT en sistemas consumidores debe filtrar por `proyecto_id = session['proyecto_activo_id']`.

## Tablas del core (en Postgres central)

| Tabla | Función |
|---|---|
| `proyectos` | Catálogo de proyectos / contratos PAZGUARD |
| `usuarios_global` | Identidades únicas para SSO |
| `sessions` | Tokens activos (permite logout global) |
| `usuario_proyecto_rol` | Pivot Usuario × Proyecto × Rol × [sistemas] |
| `proyecto_cuentas` | Cuentas dinámicas por proyecto (ej. OFICINA_CENTRAL, CONTRATO_CLIENTE) |
| `proyecto_categorias` | Categorías de gasto válidas por proyecto |
| `plantillas_proyecto` | Templates de cuentas+categorías embebidos (`seguridad_privada`, etc.) |
| `audit_log` | Audit trail de acciones sensibles (login, switch proyecto, etc.) |
| `empleados_pazguard` | Catálogo de empleados (DNI = PK) — capa transversal |
| `empleado_proyecto_asignacion` | Asignación de empleados a proyecto/destacamento |
| `asignaciones_proyecto` | Asignación temporal de usuarios a proyectos con fechas / %dedicación |
| `flota_catalogo` + `flota_asignaciones` | Vehículos / patrulleros y a qué proyecto están asignados |
| `ubicaciones` | Árbol jerárquico de ubicaciones físicas (sede, garita, puesto) |
| `sso_handover_tokens` | Tokens one-time-use para SSO entre sistemas |

## Auth flow

1. Usuario entra a cualquier sistema → si no hay cookie `pazguard_session` → redirect al Hub.
2. Hub muestra login (username + PIN). `auth.login()` valida con constant-time comparison.
3. Tras login OK, `auth.create_session()` emite token firmado (itsdangerous) y lo guarda en `sessions`.
4. Cookie `pazguard_session` (httpOnly, secure, samesite=lax) viaja a todos los sistemas que comparten el dominio raíz.
5. Para saltar a otro sistema con dominio distinto se usa `crear_handover_token()` (one-time-use, expira en 60s).
6. Cada sistema valida la sesión vía `auth.validate_session()` antes de cada request.

## RBAC

Jerarquía de roles:

| Rol | Nivel | Permisos típicos |
|---|---|---|
| `admin` | 4 | Control total del proyecto |
| `contador` / `supervisor` | 3 | Edita, valida, reportes |
| `operador` | 2 | Registra, consulta |
| `visor` / `consulta` | 1 | Solo lectura |

Además de rol, cada asignación tiene un array opcional `sistemas` (NULL = todos): permite que el contador del proyecto NO pueda entrar a RRHH aunque sea contador.

## Variables de entorno

| Variable | Obligatoria | Descripción |
|---|---|---|
| `DATABASE_URL` | sí | Postgres central |
| `PAZGUARD_CORE_SECRET` | sí | Secreto itsdangerous — **el mismo en toda la suite** |
| `PAZGUARD_COOKIE_NAME` | no | Default `pazguard_session` |
| `PAZGUARD_SESSION_TTL_HOURS` | no | Default `12` |
| `CORE_DATABASE_URL` | no | Alias fallback de `DATABASE_URL` |
| `LOG_FORMAT` | no | `json` en prod, `plain` en dev (default) |

## Onboarding de un sistema nuevo a la suite

1. Agregar `pazguard-core` a `requirements.txt` con SHA pineado.
2. Setear `DATABASE_URL` y `PAZGUARD_CORE_SECRET` (mismo que el resto de la suite) en deploy.
3. Llamar `migrations.run()` al boot (idempotente).
4. Reemplazar el login propio del sistema por el flow del core (`auth.validate_session` en middleware, redirect al Hub si no hay sesión).
5. Filtrar todas las queries propias por `proyecto_id`.
