# Changelog

Todos los cambios notables a `pazguard-core` se documentan aquí.

El formato sigue [Keep a Changelog](https://keepachangelog.com/es-ES/1.1.0/)
y este proyecto usa [Versionado Semántico](https://semver.org/lang/es/).

## [0.1.0] — 2026-05-27

### Release inicial — adaptación de `kuboc-core` para PAZGUARD SECURITY S.A.C.

Este release es una copia limpia (sin historia git) de [PREYDAT/kuboc-core](https://github.com/PREYDAT/kuboc-core) (commit base `cf16c7f`) con los siguientes cambios:

#### Renombres
- Paquete Python: `kuboc_core` → `pazguard_core`
- Package name: `kuboc-core` → `pazguard-core`
- Env vars: `KUBOC_CORE_SECRET` → `PAZGUARD_CORE_SECRET`, `KUBOC_COOKIE_NAME` → `PAZGUARD_COOKIE_NAME`, `KUBOC_SESSION_TTL_HOURS` → `PAZGUARD_SESSION_TTL_HOURS`
- Cookie default: `kuboc_session` → `pazguard_session`
- Tabla SQL: `empleados_kuboc` → `empleados_pazguard`

#### Branding
- Textos, docstrings y logs: KUBOC → PAZGUARD
- Razón social: `CONSTRUCTORA E INVERSIONES ANDINA KUBOC C&P S.A.C.` → `PAZGUARD SECURITY S.A.C.`

#### Plantillas
- **Nueva** plantilla `seguridad_privada` con cuentas (`OFICINA_CENTRAL`, `CONTRATO_CLIENTE`) y 13 categorías propias del rubro (Personal, Armamento y Equipos, Comunicación, Seguridad Electrónica, Contra Incendios, Vehículos, Infraestructura, Servicios Profesionales, Caninos K9, Gastos Generales, Seguros y Fianzas, Licencias y Autorizaciones, Tributario).
- **Mantenidas** las plantillas heredadas (`mineria_contratista`, `mineria_propia`, `construccion_civil`, `agropecuario`) por si PAZGUARD presta servicios a clientes de esos rubros.

#### Seed inicial
- Crea proyecto `PAZGUARD_INTERNO` con plantilla `seguridad_privada`.
- Crea usuario admin global `jony` con rol `admin` global y `admin` sobre el proyecto inicial.
- PIN inicial `248137` (a cambiar tras primer login).

#### Heredado sin modificación funcional (de `kuboc-core` v0.7.0)
- Auth con anti-timing-attack (hmac.compare_digest, dummy hash si user no existe).
- SSO con handover tokens one-time-use.
- RBAC matriz Usuario × Proyecto × Sistema.
- Schema completo: proyectos, usuarios_global, sessions, usuario_proyecto_rol, plantillas_proyecto, proyecto_cuentas, proyecto_categorias, audit_log, empleados_pazguard, empleado_proyecto_asignacion, asignaciones_proyecto, flota_catalogo, flota_asignaciones, ubicaciones, sso_handover_tokens.
- Helpers de empleados, flota, ubicaciones (árbol jerárquico).
- Logger JSON estructurado.
