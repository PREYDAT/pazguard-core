# pazguard-core

Librería Python compartida de la **suite PAZGUARD SECURITY S.A.C.** (empresa peruana de seguridad privada regulada por SUCAMEC).

Centraliza en una sola BD Postgres:

- **SSO** — un solo login, válido en todos los sistemas (Facturas, Logística, Operaciones, RRHH, Hub)
- **Multi-proyecto** — una instancia maneja N proyectos / contratos
- **Cuentas y categorías dinámicas por proyecto** — vía plantillas predefinidas
- **Permisos granulares** — matriz Usuario × Proyecto × Sistema (un usuario puede ser admin en P1 y visor en P2)

## Atribución

Este paquete es una adaptación de [PREYDAT/kuboc-core](https://github.com/PREYDAT/kuboc-core) (librería interna usada en la suite KUBOC). El core comparte la arquitectura de auth/proyectos/plantillas pero el branding, env vars y datos iniciales son específicos de PAZGUARD.

## Dependencias

- Python 3.11+
- Postgres 14+ (cualquier proveedor: Railway, Supabase, RDS, on-prem)
- `psycopg[binary]` 3.2+, `itsdangerous` 2.2+, `python-dotenv` 1.0+

## Instalación

En el `requirements.txt` del sistema consumidor:

```
pazguard-core @ git+https://github.com/PREYDAT/pazguard-core.git@<sha-o-tag>
```

O para desarrollo local:

```bash
pip install -e ../pazguard-core
```

## Configuración

Variables de entorno requeridas:

| Variable | Obligatoria | Descripción |
|---|---|---|
| `DATABASE_URL` | sí | Postgres central. Ej: `postgresql://user:pass@host:5432/pazguard` |
| `PAZGUARD_CORE_SECRET` | sí | Secreto para firmar sesiones (itsdangerous). **El mismo en todos los sistemas de la suite.** |
| `PAZGUARD_COOKIE_NAME` |  | Nombre de cookie. Default: `pazguard_session` |
| `PAZGUARD_SESSION_TTL_HOURS` |  | TTL de sesión. Default: `12` |
| `CORE_DATABASE_URL` |  | Alias fallback de `DATABASE_URL` para sistemas que separan BD del core de la propia. |

## Seed inicial

Tras crear la BD Postgres, ejecutar una vez:

```bash
python -m scripts.seed_inicial
```

Esto:

1. Aplica migraciones (crea las tablas del core)
2. Siembra las plantillas de proyecto (incluida `seguridad_privada`)
3. Crea el proyecto `PAZGUARD_INTERNO` (operación interna)
4. Crea el usuario admin global `jony` (PIN inicial **`248137`** — cambiar tras primer login)
5. Asigna a `jony` rol `admin` sobre el proyecto inicial

## Uso desde un sistema consumidor

```python
from pazguard_core import auth, projects, migrations

# Al arrancar la app — garantiza schema del core aplicado
migrations.run()

# En /login
user = auth.login(username='jony', pin='248137',
                  ip=request.client.host,
                  user_agent=request.headers.get('user-agent'))
if user:
    token = auth.create_session(usuario_id=user['id'], sistema='facturas',
                                ip=request.client.host)
    response.set_cookie('pazguard_session', token,
                        httponly=True, secure=True, samesite='lax')

# Middleware
session = auth.validate_session(request.cookies.get('pazguard_session'))

# Proyectos del usuario
mis_proyectos = projects.list_for_user(session['usuario_id'])

# Permisos
if projects.user_has_role(session['usuario_id'], proyecto_id,
                          rol_min='operador', sistema='facturas'):
    ...  # autorizado
```

## Plantillas disponibles

| Código | Uso |
|---|---|
| `seguridad_privada` | Empresa de seguridad privada (PAZGUARD core). Cuentas: OFICINA_CENTRAL + CONTRATO_CLIENTE. 13 categorías (Personal, Armamento, Comunicación, etc.) |
| `mineria_contratista` | Operación minera con cliente externo (heredado, útil si PAZGUARD presta servicios a clientes mineros) |
| `mineria_propia` | Operación minera directa (heredado) |
| `construccion_civil` | Obras de edificación / infraestructura (heredado) |
| `agropecuario` | Agricultura / ganadería (heredado) |

## Roles

Jerarquía (mayor incluye permisos del menor):

1. **admin** (4) — control total del proyecto
2. **contador / supervisor** (3) — edita, valida, reportes
3. **operador** (2) — registra y consulta
4. **visor / consulta** (1) — solo lectura

## Estado

Versión `0.1.0` — release inicial adaptado de `kuboc-core`.
