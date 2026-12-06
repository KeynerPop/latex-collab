"""Permisos de la sala de sincronización (D7).

La regla de seguridad es que los lectores NO pueden escribir y que esto se aplica en el
servidor, no solo deshabilitando el editor en el cliente.
"""
from fastapi import WebSocket
from pycrdt import YMessageType, YSyncMessageType

from app.models import Role

# Mensajes SYNC mediante los cuales un cliente aporta cambios al documento.
_ESCRITURA = {YSyncMessageType.SYNC_STEP2, YSyncMessageType.SYNC_UPDATE}


def es_mensaje_de_escritura(mensaje: bytes) -> bool:
    """True si el mensaje Yjs modificaría el documento (SYNC_STEP2 o SYNC_UPDATE)."""
    return (
        len(mensaje) >= 2
        and mensaje[0] == YMessageType.SYNC
        and mensaje[1] in _ESCRITURA
    )


def puede_escribir(rol: Role) -> bool:
    return rol in (Role.owner, Role.editor)


async def obtener_rol(websocket: WebSocket, project_id: int) -> Role | None:
    """Devuelve el rol del usuario en el proyecto, o None si no tiene acceso.

    FASE 1 (solo desarrollo): sin autenticación todavía, todos son editores.
    La fase 4 reemplaza esto por la consulta a Membership con la sesión del handshake.
    Se usa como dependencia de FastAPI para poder sustituirla en las pruebas
    (``app.dependency_overrides[obtener_rol]``).
    """
    return Role.editor