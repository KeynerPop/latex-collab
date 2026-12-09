"""Punto de entrada del servidor (fase 5: login GitHub, sesiones, mis proyectos)."""
import asyncio
import json
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated
from urllib.parse import parse_qs

from fastapi import Depends, FastAPI, HTTPException, Request, WebSocket
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse
from jinja2 import Environment, FileSystemLoader
from starlette.middleware.sessions import SessionMiddleware
from starlette.types import ASGIApp, Receive, Scope, Send

from app.config import settings
from app.database import crear_tablas
from app.models import Role
from app.sync.channel import CanalProyecto
from app.sync.permissions import obtener_rol
from app.sync.rooms import ServidorProyectos


class MethodOverrideMiddleware:
    """Middleware para permitir method override via _method en formularios POST."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope["method"] == "POST":
            # Leer body para buscar _method
            body = b""
            more_body = True
            while more_body:
                message = await receive()
                body += message.get("body", b"")
                more_body = message.get("more_body", False)

            # Parsear form data para _method
            if body:
                try:
                    form_data = parse_qs(body.decode("utf-8"))
                    if "_method" in form_data:
                        override_method = form_data["_method"][0].upper()
                        if override_method in {"PUT", "DELETE", "PATCH"}:
                            scope["method"] = override_method
                except Exception:
                    pass

            # Re-enviar el body
            async def receive_wrapper() -> dict:
                return {"type": "http.request", "body": body, "more_body": False}

            receive = receive_wrapper

        await self.app(scope, receive, send)

TEMPLATES_DIR = Path(__file__).resolve().parent / "templates"

# Jinja2 con caché deshabilitado (evita bug "unhashable type: dict" con request.session)
_jinja_env = Environment(
    loader=FileSystemLoader(TEMPLATES_DIR),
    auto_reload=True,
    cache_size=0,  # deshabilita caché; en prod quitar o usar caché personalizada
    enable_async=True,
)


async def render_template(name: str, context: dict, request: Request) -> HTMLResponse:
    """Renderiza una plantilla Jinja2 y devuelve HTMLResponse."""
    # Añadir helpers globales
    context.setdefault("request", request)
    context.setdefault(
        "get_flashed_messages",
        lambda with_categories=False: get_flashed_messages(request, with_categories),
    )
    template = _jinja_env.get_template(name)
    content = await template.render_async(context)
    return HTMLResponse(content)

SESSION_USER_KEY = "user_id"


@asynccontextmanager
async def lifespan(app: FastAPI):
    await crear_tablas()
    async with ServidorProyectos() as servidor:
        app.state.servidor_sync = servidor
        yield


app = FastAPI(title="LaTeX Collab Server", lifespan=lifespan)

# Middleware de sesiones firmadas en cookie (https_only=True en producción con TLS)
app.add_middleware(
    SessionMiddleware, secret_key=settings.secret_key, https_only=not settings.dev_mode
)
# Permite method override via _method en formularios POST
app.add_middleware(MethodOverrideMiddleware)


# ───────────────────────── Helpers de sesión y plantillas ─────────────────────────

def get_current_user_id(request: Request) -> int | None:
    """Obtiene el ID del usuario de la sesión, o None si no hay sesión."""
    return request.session.get(SESSION_USER_KEY)


def require_user(request: Request) -> int:
    """Obtiene el ID del usuario o lanza 401."""
    user_id = get_current_user_id(request)
    if user_id is None:
        raise HTTPException(status_code=401, detail="no autenticado")
    return user_id


async def get_user(request: Request) -> dict | None:
    """Obtiene el usuario actual con todos sus datos."""
    user_id = get_current_user_id(request)
    if user_id is None:
        return None
    from sqlmodel import select

    from app.database import obtener_sesion
    from app.models import User

    async with obtener_sesion() as session:
        result = await session.exec(select(User).where(User.id == user_id))
        user = result.first()
    if user:
        return {
            "id": user.id,
            "github_id": user.github_id,
            "login": user.login,
            "display_name": user.display_name,
            "avatar_url": user.avatar_url,
        }
    return None


def flash(request: Request, message: str, category: str = "info") -> None:
    """Añade un mensaje flash a la sesión."""
    if "_flashes" not in request.session:
        request.session["_flashes"] = []
    request.session["_flashes"].append((category, message))


def get_flashed_messages(request: Request, with_categories: bool = False):
    """Obtiene y limpia los mensajes flash de la sesión."""
    flashes = request.session.pop("_flashes", [])
    if with_categories:
        return flashes
    return [msg for _, msg in flashes]


# ───────────────────────── Autenticación GitHub ─────────────────────────

@app.get("/auth/login")
async def login_github(request: Request):
    """Inicia el flujo OAuth con GitHub."""
    from app.auth import oauth

    # Forzar localhost para que la cookie de sesión y el callback coincidan.
    # GitHub solo permite un callback URL en OAuth Apps.
    host = request.headers.get("host", "")
    if host.startswith("127.0.0.1:"):
        # Redirigir a localhost antes de iniciar OAuth
        return RedirectResponse(url=request.url.replace(netloc="localhost:8000"))

    redirect_uri = str(request.url_for("auth_github_callback"))
    return await oauth.github.authorize_redirect(request, redirect_uri)


@app.get("/auth/github/callback")
async def auth_github_callback(request: Request):
    """Callback de GitHub OAuth."""
    from app.auth import oauth, obtener_usuario_github
    from app.database import get_or_create_user, obtener_sesion

    try:
        token = await oauth.github.authorize_access_token(request)
    except Exception as e:
        flash(request, f"Error en la autenticación: {e}", "error")
        return RedirectResponse(url="/", status_code=302)

    if not token:
        flash(request, "No se pudo obtener el token de acceso", "error")
        return RedirectResponse(url="/", status_code=302)

    try:
        user_data = await obtener_usuario_github(token)
    except Exception as e:
        flash(request, f"Error al obtener datos de GitHub: {e}", "error")
        return RedirectResponse(url="/", status_code=302)

    async with obtener_sesion() as session:
        user = await get_or_create_user(
            session,
            github_id=user_data["id"],
            login=user_data["login"],
            display_name=user_data.get("name") or user_data.get("display_name"),
            avatar_url=user_data.get("avatar_url"),
        )

    request.session[SESSION_USER_KEY] = user.id
    flash(request, f"Bienvenido, {user.display_name or user.login}!", "success")
    return RedirectResponse(url="/proyectos", status_code=302)


@app.post("/auth/logout")
async def logout(request: Request):
    """Cierra la sesión del usuario."""
    request.session.clear()
    return RedirectResponse(url="/", status_code=302)


# ───────────────────────── Páginas principales ─────────────────────────

@app.get("/", response_class=HTMLResponse)
async def index(request: Request):
    """Página de inicio: redirige a proyectos si hay sesión, sino muestra landing."""
    user = await get_user(request)
    if user:
        return RedirectResponse(url="/proyectos", status_code=302)
    return await render_template("landing.html", {"user": None}, request)


@app.get("/proyectos", response_class=HTMLResponse)
async def listar_proyectos_page(request: Request):
    """Lista los proyectos del usuario (página HTML)."""
    user_id = require_user(request)
    user = await get_user(request)

    from app.database import get_user_projects, obtener_sesion

    async with obtener_sesion() as session:
        proyectos = await get_user_projects(session, user_id)

    proyectos_data = [
        {
            "id": p.id,
            "name": p.name,
            "role": role.value,
            "github_repo": p.github_repo,
            "created_at": p.created_at,
        }
        for p, role in proyectos
    ]

    return await render_template(
        "proyectos.html", {"user": user, "proyectos": proyectos_data}, request
    )


@app.get("/proyectos/nuevo", response_class=HTMLResponse)
async def nuevo_proyecto_page(request: Request):
    """Formulario para crear un nuevo proyecto."""
    user = await get_user(request)
    return await render_template("proyecto_nuevo.html", {"user": user}, request)


@app.post("/proyectos/nuevo")
async def crear_proyecto_page(request: Request):
    """Crea un nuevo proyecto desde el formulario."""
    user_id = require_user(request)
    form = await request.form()
    name = form.get("name", "").strip()

    if not name:
        flash(request, "El nombre es requerido", "error")
        return RedirectResponse(url="/proyectos/nuevo", status_code=303)

    from app.database import create_project, obtener_sesion

    async with obtener_sesion() as session:
        project = await create_project(session, user_id, name)

    flash(request, f"Proyecto '{project.name}' creado", "success")
    return RedirectResponse(url=f"/proyecto/{project.id}", status_code=303)


@app.get("/proyecto/{project_id}", response_class=HTMLResponse)
async def editor_proyecto(request: Request, project_id: int):
    """Editor del proyecto."""
    user_id = require_user(request)
    user = await get_user(request)

    from app.database import get_project_with_membership, obtener_sesion

    async with obtener_sesion() as session:
        result = await get_project_with_membership(session, project_id, user_id)

    if result is None:
        raise HTTPException(status_code=403, detail="no autorizado")

    project, role = result

    # Color determinista por usuario para cursores
    import hashlib
    color_hash = hashlib.md5(str(user_id).encode()).hexdigest()[:6]
    user_color = f"#{color_hash}"

    return await render_template(
        "editor.html",
        {"user": user, "proyecto": project, "rol": role, "user_color": user_color},
        request,
    )


@app.get("/proyecto/{project_id}/config", response_class=HTMLResponse)
async def config_proyecto(request: Request, project_id: int):
    """Página de configuración del proyecto."""
    user_id = require_user(request)
    user = await get_user(request)

    from app.database import get_project_with_membership, obtener_sesion

    async with obtener_sesion() as session:
        result = await get_project_with_membership(session, project_id, user_id)

    if result is None:
        raise HTTPException(status_code=403, detail="no autorizado")

    project, role = result

    return await render_template(
        "proyecto_config.html",
        {"user": user, "proyecto": project, "rol": role},
        request,
    )


# ───────────────────────── API: Proyectos ─────────────────────────

@app.get("/api/proyectos")
async def api_listar_proyectos(request: Request) -> list[dict]:
    """Lista los proyectos del usuario actual (JSON)."""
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
async def api_crear_proyecto(request: Request, datos: dict) -> dict:
    """Crea un nuevo proyecto (JSON)."""
    user_id = require_user(request)

    name = datos.get("name", "").strip()
    if not name:
        raise HTTPException(status_code=422, detail="nombre requerido")

    from app.database import create_project, obtener_sesion

    async with obtener_sesion() as session:
        project = await create_project(session, user_id, name)
        project_data = {
            "id": project.id,
            "name": project.name,
            "role": "owner",
            "github_repo": project.github_repo,
            "created_at": project.created_at.isoformat() if project.created_at else None,
        }

    return project_data


@app.get("/api/proyectos/{project_id}")
async def api_obtener_proyecto(project_id: int, request: Request) -> dict:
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


@app.delete("/api/proyectos/{project_id}")
async def api_eliminar_proyecto(project_id: int, request: Request):
    """Elimina un proyecto (solo owner) y redirige a la lista de proyectos."""
    user_id = require_user(request)

    from app.database import delete_project, get_membership_role, obtener_sesion
    from app.models import Role

    async with obtener_sesion() as session:
        role = await get_membership_role(session, project_id, user_id)
        if role != Role.owner:
            raise HTTPException(status_code=403, detail="solo el owner puede eliminar")

        await delete_project(session, project_id)

    flash(request, "Proyecto eliminado", "success")
    return RedirectResponse(url="/proyectos", status_code=303)


@app.get("/api/proyectos/{project_id}/history")
async def api_historial_proyecto(
    project_id: int,
    request: Request,
    limit: int = 50,
    offset: int = 0,
) -> list[dict]:
    """Obtiene el historial de eventos del proyecto (paginado)."""
    user_id = require_user(request)

    from app.database import get_eventos, get_membership_role, obtener_sesion

    async with obtener_sesion() as session:
        role = await get_membership_role(session, project_id, user_id)
        if role is None:
            raise HTTPException(status_code=403, detail="no autorizado")

        eventos = await get_eventos(session, project_id, limit=limit, offset=offset)

    return [
        {
            "id": e.id,
            "tipo": e.tipo.value,
            "archivo": e.archivo,
            "datos": e.datos_json,
            "timestamp": e.timestamp.isoformat() if e.timestamp else None,
            "user_id": e.user_id,
        }
        for e in eventos
    ]


@app.post("/api/proyectos/{project_id}/history")
async def api_registrar_evento(
    project_id: int,
    request: Request,
    datos: dict,
) -> dict:
    """Registra un evento en el historial del proyecto (editado desde el cliente)."""
    user_id = require_user(request)

    from app.database import create_evento, get_membership_role, obtener_sesion
    from app.models import EventoTipo

    async with obtener_sesion() as session:
        role = await get_membership_role(session, project_id, user_id)
        if role is None:
            raise HTTPException(status_code=403, detail="no autorizado")

        tipo_str = datos.get("tipo", "edicion")
        try:
            tipo = EventoTipo(tipo_str)
        except ValueError:
            tipo = EventoTipo.edicion

        archivo = datos.get("archivo")
        evento_datos = datos.get("datos")

        evento = await create_evento(
            session,
            project_id=project_id,
            user_id=user_id,
            tipo=tipo,
            archivo=archivo,
            datos=evento_datos,
        )

    evento_data = {
        "id": evento.id,
        "tipo": evento.tipo.value,
        "archivo": evento.archivo,
        "datos": evento.datos_json,
        "timestamp": evento.timestamp.isoformat() if evento.timestamp else None,
        "user_id": evento.user_id,
    }
    # Broadcast a SSE subscribers (no await para no bloquear)
    asyncio.create_task(_broadcast_historial(project_id, evento_data))

    return evento_data


# SSE: stream de historial en tiempo real
_historial_subs: dict[int, list[asyncio.Queue]] = {}


async def _broadcast_historial(project_id: int, evento: dict) -> None:
    """Envía evento a todos los suscriptores SSE del proyecto."""
    for q in _historial_subs.get(project_id, []):
        try:
            q.put_nowait(evento)
        except asyncio.QueueFull:
            pass  # descartar si el cliente va lento


@app.get("/api/proyectos/{project_id}/history/stream")
async def api_historial_stream(project_id: int, request: Request):
    """Server-Sent Events para actualizaciones de historial en tiempo real."""
    user_id = require_user(request)

    from app.database import get_membership_role, obtener_sesion

    async with obtener_sesion() as session:
        role = await get_membership_role(session, project_id, user_id)
        if role is None:
            raise HTTPException(status_code=403, detail="no autorizado")

    q: asyncio.Queue = asyncio.Queue(maxsize=50)
    _historial_subs.setdefault(project_id, []).append(q)

    async def event_generator():
        try:
            # Heartbeat inicial
            yield f"data: {json.dumps({'type': 'connected'})}\n\n"
            while True:
                evento = await q.get()
                yield f"data: {json.dumps({'type': 'event', 'event': evento})}\n\n"
        except asyncio.CancelledError:
            pass
        finally:
            subs = _historial_subs.get(project_id, [])
            if q in subs:
                subs.remove(q)

    from starlette.responses import StreamingResponse
    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",  # desactiva buffering en nginx
        },
    )


# ───────────────────────── API: Invitaciones ─────────────────────────

@app.post("/api/proyectos/{project_id}/invitaciones")
async def api_crear_invitacion(project_id: int, request: Request, datos: dict) -> dict:
    """Crea una invitación para un proyecto."""
    user_id = require_user(request)

    from app.database import create_invite, get_membership_role, obtener_sesion

    async with obtener_sesion() as session:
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
async def api_ver_invitacion(token: str) -> dict:
    """Muestra información de una invitación (pública, sin autenticación)."""
    from sqlmodel import select

    from app.database import get_invite, obtener_sesion
    from app.models import Project

    async with obtener_sesion() as session:
        invite = await get_invite(session, token)

    if invite is None:
        raise HTTPException(status_code=404, detail="invitación no encontrada")

    async with obtener_sesion() as session:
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
async def api_aceptar_invitacion(token: str, request: Request) -> dict:
    """Acepta una invitación y une al usuario al proyecto."""
    user_id = require_user(request)

    from app.database import get_invite, obtener_sesion, use_invite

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

        invite_project_id = invite.project_id
        invite_role = invite.role

        ok = await use_invite(session, invite, user_id)

    if not ok:
        raise HTTPException(status_code=409, detail="ya eres miembro de este proyecto")

    return {"project_id": invite_project_id, "role": invite_role.value}


# ───────────────────────── Página de invitación (pública) ─────────────────────────

@app.get("/invitar/{token}", response_class=HTMLResponse)
async def pagina_invitacion(request: Request, token: str):
    """Página para ver y aceptar una invitación."""
    from sqlmodel import select

    from app.database import get_invite, obtener_sesion
    from app.models import Project

    async with obtener_sesion() as session:
        invite = await get_invite(session, token)

    if invite is None:
        raise HTTPException(status_code=404, detail="invitación no encontrada")

    if invite.expires_at:
        from datetime import UTC, datetime
        if invite.expires_at < datetime.now(UTC):
            user = await get_user(request)
            return await render_template(
                "base.html", {"user": user, "error": "Esta invitación ha expirado"}, request
            )

    if invite.max_uses and invite.uses >= invite.max_uses:
        user = await get_user(request)
        return await render_template(
            "base.html",
            {"user": user, "error": "Esta invitación ya no tiene usos disponibles"},
            request,
        )

    async with obtener_sesion() as session:
        result = await session.exec(select(Project).where(Project.id == invite.project_id))
        project = result.first()

    if project is None:
        raise HTTPException(status_code=404, detail="proyecto no encontrado")

    user = await get_user(request)

    if user:
        # Usuario logueado: mostrar botón para aceptar
        return await render_template(
            "invitacion.html",
            {"user": user, "project": project, "invite": invite},
            request,
        )
    else:
        # Usuario no logueado: pedir login primero
        request.session["pending_invite"] = token
        return RedirectResponse(url="/auth/login", status_code=302)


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


# ───────────────────────── Salud y estáticos ─────────────────────────

@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.get("/editor.js")
def editor_js() -> FileResponse:
    web_dir = TEMPLATES_DIR.parent.parent.parent / "web"
    return FileResponse(web_dir / "editor.js", media_type="text/javascript")