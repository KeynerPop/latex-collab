"""Salas de sincronización: una por proyecto, persistidas en SQLite (D3, D4)."""
import os
from logging import Logger

from anyio import Lock
from pycrdt import Doc, Map, Text
from pycrdt.store import SQLiteYStore, YDocNotFound
from pycrdt.websocket import WebsocketServer, YRoom, exception_logger

ARCHIVO_INICIAL = "main.tex"
PLANTILLA = (
    "\\documentclass{article}\n\\begin{document}\nHola, mundo.\n\\end{document}\n"
)


class AlmacenProyectos(SQLiteYStore):
    """Todas las salas comparten un único archivo SQLite (una fila de ruta por proyecto)."""

    db_path = os.environ.get("LATEXCOLLAB_DB", "ydocs.db")


def sembrar_documento(ydoc: Doc) -> bool:
    """D4: el documento es un mapa nombre de archivo -> texto. Crea main.tex si no existe.

    Se hace en el servidor (una sola vez, al crear la sala) para evitar que dos clientes
    creen a la vez el mismo texto y uno de los dos pierda su contenido.
    """
    archivos: Map = ydoc.get("files", type=Map)
    if ARCHIVO_INICIAL in archivos:
        return False
    archivos[ARCHIVO_INICIAL] = Text(PLANTILLA)
    return True


class ServidorProyectos(WebsocketServer):
    """WebsocketServer cuyas salas se persisten y se recuperan del almacén SQLite."""

    def __init__(self, *, log: Logger | None = None, **kwargs):
        super().__init__(exception_handler=exception_logger, log=log, **kwargs)
        self._lock_salas = Lock()

    async def get_room(self, name: str) -> YRoom:
        # El lock evita que una segunda conexión reciba la sala antes de terminar de cargarla.
        async with self._lock_salas:
            if name in self.rooms:
                return await super().get_room(name)
            return await self._crear_sala(name)

    async def _crear_sala(self, name: str) -> YRoom:
        ystore = AlmacenProyectos(name, log=self.log)
        room = YRoom(
            ystore=ystore,
            exception_handler=self.exception_handler,
            log=self.log,
            ready=False,  # no observar ni sincronizar hasta cargar el estado guardado
        )
        self.rooms[name] = room
        await self.start_room(room)  # esto arranca también el almacén
        await ystore.started.wait()
        # YRoom NO carga el almacén por sí sola: hay que aplicar las actualizaciones.
        try:
            await ystore.apply_updates(room.ydoc)
        except YDocNotFound:
            pass  # proyecto nuevo
        # Sembrar ANTES de ready para que el cliente lo reciba en el sync inicial
        sembrar_documento(room.ydoc)
        room.ready = True
        await room.ydoc_observed.wait()  # a partir de aquí los cambios se persisten
        return room

    async def delete_room(self, *, name: str | None = None, room: YRoom | None = None) -> None:
        """Guarda el estado completo antes de cerrar la sala.

        La librería escribe cada cambio en SQLite en una tarea aparte; si el último usuario se
        va justo después de editar, borrar la sala cancelaría esa escritura y se perdería el
        cambio. Escribir el estado completo es idempotente en Yjs, así que es seguro.
        """
        if name is not None and room is not None:
            raise RuntimeError("Pasa solo name o room")
        async with self._lock_salas:
            if name is None:
                name = self.get_room_name(room)
            sala = self.rooms.get(name)
            if sala is None or sala.clients:
                return  # ya se borró, o alguien se conectó mientras tanto
            if sala.ystore is not None:
                await sala.ystore.encode_state_as_update(sala.ydoc)
            await super().delete_room(name=name)

    async def __aexit__(self, exc_type, exc_value, exc_tb):
        # Al apagar el servidor, guarda todas las salas abiertas antes de cancelar sus tareas.
        for sala in list(self.rooms.values()):
            if sala.ystore is not None and sala.ystore.started.is_set():
                await sala.ystore.encode_state_as_update(sala.ydoc)
        return await super().__aexit__(exc_type, exc_value, exc_tb)