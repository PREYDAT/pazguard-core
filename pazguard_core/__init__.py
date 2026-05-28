"""pazguard-core — Librería compartida de la suite PAZGUARD SECURITY S.A.C.

Uso típico desde un sistema consumidor (Facturas, Ops, Logística, RRHH):

    from pazguard_core import auth, projects

    # Al logueo
    user = auth.login(username='jony', pin='248137')
    if user:
        token = auth.create_session(user_id=user['id'], sistema='facturas')
        # setear cookie pazguard_session con el token

    # En cada request
    session = auth.validate_session(token)
    if not session:
        return redirect('/login')

    # Proyectos del usuario
    mis_proyectos = projects.list_for_user(user_id=session['user_id'])
    activo = projects.get_active(session)
    # filtrar queries con activo['id']
"""
from pazguard_core import (
    auth, projects, templates, db, migrations, logging_json,
    empleados, asignaciones,
    flota,
    ubicaciones,
)

__version__ = "0.1.0"  # initial release adaptado de kuboc-core
__all__ = [
    "auth", "projects", "templates", "db", "migrations", "logging_json",
    "empleados", "asignaciones", "flota", "ubicaciones",
]
