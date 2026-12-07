"""Permisos de la sala de sincronización (D7).

La regla de seguridad es que los lectores NO pueden escribir y que esto se aplica en el
servidor, no solo deshabilitando el editor en el cliente.
"""
import json
from collections.abc import Callable

from fastapi import WebSocket
from itsdangerous import BadSignature, TimestampSigner
from pycrdt import YMessageType, YSyncMessageType
from sqlmodel import select

from app.database import obtener_sesion
from app.models import Membership, Role

# Mensajes SYNC mediante los cuales un cliente aporta cambios al documento.
_ESCRITURA = {YSyncMessageType.SYNC_STEP2, YSyncMessageType.SYNC_UPDATE}

# Clave para firmar/verificar la cookie de sesión (debe coincidir con SessionMiddleware)
SECRET_KEY = "dev-secret-change-in-production"
SESSION_COOKIE_NAME = "session"
SESSION_USER_KEY = "user_id"
SIGNER = TimestampSigner(SECRET_KEY)

# Función para resolver el rol; se puede sustituir en pruebas (app.dependency_overrides no
# funciona en TestClient para WebSocket).
_resolver_rol: Callable[[WebSocket, int], Role | None] | None = None


def set_resolver_rol(fn: Callable[[WebSocket, int], Role | None] | None) -> None:
    """Sustituye la función de resolución de rol (para pruebas)."""
    global _resolver_rol
    _resolver_rol = fn


def es_mensaje_de_escritura(mensaje: bytes) -> bool:
    """True si el mensaje Yjs modificaría el documento (SYNC_STEP2 o SYNC_UPDATE)."""
    return (
        len(mensaje) >= 2
        and mensaje[0] == YMessageType.SYNC
        and mensaje[1] in _ESCRITURA
    )


def puede_escribir(rol: Role) -> bool:
    return rol in (Role.owner, Role.editor)


def _extraer_user_id_de_cookie(websocket: WebSocket) -> int | None:
    """Extrae el user_id de la cookie de sesión firmada en el handshake WebSocket."""
    cookie_header = websocket.headers.get("cookie", "")
    if not cookie_header:
        return None

    # Buscar la cookie de sesión
    for part in cookie_header.split(";"):
        part = part.strip()
        if part.startswith(f"{SESSION_COOKIE_NAME}="):
            valor = part[len(f"{SESSION_COOKIE_NAME}=") :]
            try:
                # La cookie de Starlette SessionMiddleware usa itsdangerous.TimestampSigner
                # El valor está firmado; decodificamos y verificamos
                datos = SIGNER.unsign(valor.encode(), max_age=30 * 24 * 3600)  # 30 días
                session_data = json.loads(datos.decode())
                return session_data.get(SESSION_USER_KEY)
            except (BadSignature, ValueError, json.JSONDecodeError):
                return None
    return None


async def _obtener_rol_real(websocket: WebSocket, project_id: int) -> Role | None:
    """Implementación real: extrae user_id de la cookie y consulta Membership."""
    user_id = _extraer_user_id_de_cookie(websocket)
    if user_id is None:
        # MODO DESARROLLO: sin cookie → editor (para probar sin login GitHub).
        # En producción (fase 5+) esto devolverá None y requerirá login.
        import os
        if os.environ.get("LATEXCOLLAB_DEV", "1") == "1":
            return Role.editor
        return None

    async with obtener_sesion() as session:
        result = await session.exec(
            select(Membership.role).where(
                Membership.project_id == project_id, Membership.user_id == user_id
            )
        )
        return result.first()


async def obtener_rol(websocket: WebSocket, project_id: int) -> Role | None:
    """Devuelve el rol del usuario en el proyecto, o None si no tiene acceso.

    En producción usa la cookie de sesión; en pruebas puede sustituirse con
    ``set_resolver_rol``.
    """
    if _resolver_rol is not None:
        return _resolver_rol(websocket, project_id)
    return await _obtener_rol_real(websocket, project_id)