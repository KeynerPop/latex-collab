"""Punto de entrada del servidor (fase 4: modelo de datos, invitaciones, permisos)."""
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Request, WebSocket
from fastapi.responses import FileResponse
from starlette.middleware.sessions import SessionMiddleware

from app.database import crear_tablas, obtener_sesion
from app.models import Role
from app.sync.channel import CanalProyecto
from app.sync.permissions import obtener_rol
from app.sync.rooms import ServidorProyectos

WEB_DIR = Path(__file__).resolve().parents[2] / "web"

# Cookie de sesión firmada (clave en variable de entorno en producción)
SECRET_KEY = "dev-secret-change-in-production"  # TODO: leer de entorno


@asynccontextmanager
async def lifespan(app: FastAPI):
    await crear_tablas()
    async with ServidorProyectos() as servidor:
        app.state.servidor_sync = servidor
        yield


app = FastAPI(title="LaTeX Collab Server", lifespan=lifespan)

# Middleware de sesiones firmadas en cookie
app.add_middleware(SessionMiddleware, secret_key=SECRET_KEY, https_only=False)


# ───────────────────────── Endpoints de salud y estáticos ─────────────────────────

@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.get("/")
def index() -> FileResponse:
    return FileResponse(WEB_DIR / "index.html")


@app.get("/editor.js")
def editor_js() -> FileResponse:
    return FileResponse(WEB_DIR / "editor.js", media_type="text/javascript")


# ───────────────────────── Helpers de sesión ─────────────────────────

SESSION_USER_KEY = "user_id"


def get_current_user_id(request: Request) -> int | None:
    """Obtiene el ID del usuario de la sesión, o None si no hay sesión."""
    return request.session.get(SESSION_USER_KEY)


def require_user(request: Request) -> int:
    """Obtiene el ID del usuario o lanza 401."""
    user_id = get_current_user_id(request)
    if user_id is None:
        raise HTTPException(status_code=401, detail="no autenticado")
    return user_id


# ───────────────────────── API: Proyectos ─────────────────────────

@app.get("/api/proyectos")
async def listar_proyectos(request: Request) -> list[dict]:
    """Lista los proyectos del usuario actual."""
    user_id = require_user(request)

    from app.database import get_user_projects, obtener_sesion

    async with obtener_sesion() as session:
        proyectos = await get_user_projects(session, user_id)

    return [
        {
            "id": p.id,
            "name": p.name,
            "role": role.value,
            "github_repo": p.github_repo,
            "created_at": p.created_at.isoformat() if p.created_at else None,
        }
        for p, role in proyectos
    ]


@app.post("/api/proyectos")
async def crear_proyecto(request: Request, datos: dict) -> dict:
    """Crea un nuevo proyecto."""
    user_id = require_user(request)

    name = datos.get("name", "").strip()
    if not name:
        raise HTTPException(status_code=422, detail="nombre requerido")

    from app.database import create_project, obtener_sesion

    async with obtener_sesion() as session:
        project = await create_project(session, user_id, name)
        # Extraer datos antes de cerrar la sesión para evitar DetachedInstanceError
        project_data = {
            "id": project.id,
            "name": project.name,
            "role": "owner",
            "github_repo": project.github_repo,
            "created_at": project.created_at.isoformat() if project.created_at else None,
        }

    return project_data


@app.get("/api/proyectos/{project_id}")
async def obtener_proyecto(project_id: int, request: Request) -> dict:
    """Obtiene un proyecto si el usuario tiene acceso."""
    user_id = require_user(request)

    from app.database import get_project_with_membership, obtener_sesion

    async with obtener_sesion() as session:
        result = await get_project_with_membership(session, project_id, user_id)

    if result is None:
        raise HTTPException(status_code=403, detail="no autorizado")

    project, role = result
    return {
        "id": project.id,
        "name": project.name,
        "role": role.value,
        "github_repo": project.github_repo,
        "created_at": project.created_at.isoformat() if project.created_at else None,
    }


# ───────────────────────── API: Invitaciones ─────────────────────────

@app.post("/api/proyectos/{project_id}/invitaciones")
async def crear_invitacion(project_id: int, request: Request, datos: dict) -> dict:
    """Crea una invitación para un proyecto."""
    user_id = require_user(request)

    from app.database import get_membership_role, create_invite, obtener_sesion

    async with obtener_sesion() as session:
        # Verificar que el usuario es owner o editor
        role = await get_membership_role(session, project_id, user_id)
        if role not in (Role.owner, Role.editor):
            raise HTTPException(status_code=403, detail="no autorizado")

        invite_role = Role(datos.get("role", "viewer"))
        if invite_role == Role.owner:
            raise HTTPException(status_code=422, detail="no se puede invitar como owner")

        expires_at = datos.get("expires_at")
        max_uses = datos.get("max_uses")

        invite = await create_invite(
            session, project_id, invite_role, expires_at, max_uses
        )

    return {
        "token": invite.token,
        "url": f"/invitar/{invite.token}",
        "role": invite.role.value,
        "expires_at": invite.expires_at.isoformat() if invite.expires_at else None,
        "max_uses": invite.max_uses,
    }


@app.get("/api/invitaciones/{token}")
async def ver_invitacion(token: str) -> dict:
    """Muestra información de una invitación (pública, sin autenticación)."""
    from app.database import get_invite, obtener_sesion

    async with obtener_sesion() as session:
        invite = await get_invite(session, token)

    if invite is None:
        raise HTTPException(status_code=404, detail="invitación no encontrada")

    from app.database import obtener_sesion
    from sqlmodel import select
    from app.models import Project

    async with obtener_sesion() as session:
        # Obtener info del proyecto sin requerir usuario
        result = await session.exec(select(Project).where(Project.id == invite.project_id))
        project = result.first()

    if project is None:
        raise HTTPException(status_code=404, detail="proyecto no encontrado")

    return {
        "project_id": project.id,
        "project_name": project.name,
        "role": invite.role.value,
        "expires_at": invite.expires_at.isoformat() if invite.expires_at else None,
        "max_uses": invite.max_uses,
        "uses": invite.uses,
    }


@app.post("/api/invitaciones/{token}/aceptar")
async def aceptar_invitacion(token: str, request: Request) -> dict:
    """Acepta una invitación y une al usuario al proyecto."""
    user_id = require_user(request)

    from app.database import get_invite, use_invite, obtener_sesion

    async with obtener_sesion() as session:
        invite = await get_invite(session, token)
        if invite is None:
            raise HTTPException(status_code=404, detail="invitación no encontrada")

        if invite.expires_at:
            from datetime import UTC, datetime
            if invite.expires_at < datetime.now(UTC):
                raise HTTPException(status_code=410, detail="invitación expirada")

        if invite.max_uses and invite.uses >= invite.max_uses:
            raise HTTPException(status_code=410, detail="invitación agotada")

        # Extraer datos antes de cerrar la sesión
        invite_project_id = invite.project_id
        invite_role = invite.role

        ok = await use_invite(session, invite, user_id)

    if not ok:
        raise HTTPException(status_code=409, detail="ya eres miembro de este proyecto")

    return {"project_id": invite_project_id, "role": invite_role.value}


# ───────────────────────── WebSocket de sincronización ─────────────────────────

@app.websocket("/ws/proyecto/{project_id}")
async def ws_proyecto(
    websocket: WebSocket,
    project_id: int,
    rol: Annotated[Role | None, Depends(obtener_rol)],
) -> None:
    # Los permisos se validan en el handshake, antes de aceptar la conexión.
    if rol is None:
        await websocket.close(code=1008)  # policy violation
        return
    await websocket.accept()
    canal = CanalProyecto(websocket, f"proyecto/{project_id}", rol)
    await websocket.app.state.servidor_sync.serve(canal)