"""Punto de entrada del servidor (fase 1: sincronización en tiempo real)."""
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, WebSocket
from fastapi.responses import FileResponse

from app.models import Role
from app.sync.channel import CanalProyecto
from app.sync.permissions import obtener_rol
from app.sync.rooms import ServidorProyectos

WEB_DIR = Path(__file__).resolve().parents[2] / "web"


@asynccontextmanager
async def lifespan(app: FastAPI):
    async with ServidorProyectos() as servidor:
        app.state.servidor_sync = servidor
        yield


app = FastAPI(title="LaTeX Collab Server", lifespan=lifespan)


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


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


@app.get("/")
def index() -> FileResponse:
    return FileResponse(WEB_DIR / "index.html")


@app.get("/editor.js")
def editor_js() -> FileResponse:
    return FileResponse(WEB_DIR / "editor.js", media_type="text/javascript")