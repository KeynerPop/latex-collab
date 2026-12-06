"""Adaptador entre un WebSocket de FastAPI y el protocolo Channel de pycrdt."""
from fastapi import WebSocket, WebSocketDisconnect

from app.models import Role
from app.sync.permissions import es_mensaje_de_escritura, puede_escribir


class CanalProyecto:
    """Canal por conexión. Descarta en el servidor los cambios de quien no puede escribir."""

    def __init__(self, websocket: WebSocket, path: str, rol: Role):
        self._ws = websocket
        self._path = path
        self._rol = rol

    @property
    def path(self) -> str:
        return self._path

    def __aiter__(self):
        return self

    async def __anext__(self) -> bytes:
        while True:
            try:
                mensaje = await self.recv()
            except (WebSocketDisconnect, RuntimeError):
                raise StopAsyncIteration from None
            if not puede_escribir(self._rol) and es_mensaje_de_escritura(mensaje):
                continue  # D7: el lector no escribe, se descarta sin avisar
            return mensaje

    async def send(self, message: bytes) -> None:
        await self._ws.send_bytes(message)

    async def recv(self) -> bytes:
        return await self._ws.receive_bytes()