import pytest
from fastapi.testclient import TestClient
from pycrdt import (
    Doc,
    Map,
    YMessageType,
    create_sync_message,
    create_update_message,
    handle_sync_message,
)

from app.main import app
from app.models import Role
from app.sync.permissions import es_mensaje_de_escritura, set_resolver_rol
from app.sync.rooms import PLANTILLA, AlmacenProyectos

URL = "/ws/proyecto/1"


@pytest.fixture(autouse=True)
def db_temporal(tmp_path, monkeypatch):
    monkeypatch.setattr(AlmacenProyectos, "db_path", str(tmp_path / "ydocs.db"))
    yield
    set_resolver_rol(None)


def con_rol(rol: Role | None):
    set_resolver_rol(lambda websocket, project_id: rol)


def sincronizar(ws, doc: Doc) -> None:
    """Handshake Yjs: pide el estado del servidor y le entrega el nuestro."""
    ws.send_bytes(create_sync_message(doc))
    for _ in range(2):  # SYNC_STEP1 del servidor + SYNC_STEP2 en respuesta al nuestro
        msg = ws.receive_bytes()
        assert msg[0] == YMessageType.SYNC
        respuesta = handle_sync_message(msg[1:], doc)
        if respuesta is not None:
            ws.send_bytes(respuesta)


def texto(doc: Doc) -> str:
    return str(doc.get("files", type=Map)["main.tex"])


def escribir(ws, doc: Doc, extra: str) -> None:
    antes = doc.get_state()
    t = doc.get("files", type=Map)["main.tex"]
    t.insert(len(t), extra)
    ws.send_bytes(create_update_message(doc.get_update(antes)))


def test_proyecto_nuevo_trae_main_tex():
    con_rol(Role.editor)
    with TestClient(app) as c, c.websocket_connect(URL) as ws:
        doc = Doc()
        sincronizar(ws, doc)
        assert texto(doc) == PLANTILLA


def test_dos_editores_se_ven():
    con_rol(Role.editor)
    with TestClient(app) as c:
        with c.websocket_connect(URL) as ws_a, c.websocket_connect(URL) as ws_b:
            a, b = Doc(), Doc()
            sincronizar(ws_a, a)
            sincronizar(ws_b, b)
            escribir(ws_a, a, "% hola de A\n")
            msg = ws_b.receive_bytes()  # el servidor retransmite el cambio
            handle_sync_message(msg[1:], b)
            assert texto(b) == texto(a) == PLANTILLA + "% hola de A\n"


def test_lector_no_puede_escribir():
    con_rol(Role.editor)
    with TestClient(app) as c:
        with c.websocket_connect(URL) as ws_a:  # editor mantiene la sala abierta
            a = Doc()
            sincronizar(ws_a, a)
            con_rol(Role.viewer)
            with c.websocket_connect(URL) as ws_v:
                v = Doc()
                sincronizar(ws_v, v)
                assert texto(v) == PLANTILLA  # el lector sí puede leer
                escribir(ws_v, v, "% intruso\n")
            con_rol(Role.editor)
            with c.websocket_connect(URL) as ws_b:
                b = Doc()
                sincronizar(ws_b, b)
                assert texto(b) == PLANTILLA  # el cambio del lector se descartó


def test_sin_acceso_cierra_la_conexion():
    con_rol(None)
    with TestClient(app) as c, pytest.raises(Exception):  # noqa: B017  (WebSocketDisconnect)
        with c.websocket_connect(URL):
            pass


def test_el_documento_sobrevive_al_reinicio():
    con_rol(Role.editor)
    with TestClient(app) as c, c.websocket_connect(URL) as ws:
        d = Doc()
        sincronizar(ws, d)
        escribir(ws, d, "% persistente\n")
        sincronizar(ws, Doc())  # ida y vuelta: garantiza que el servidor procesó el cambio
    with TestClient(app) as c, c.websocket_connect(URL) as ws:  # servidor "reiniciado"
        d2 = Doc()
        sincronizar(ws, d2)
        assert texto(d2) == PLANTILLA + "% persistente\n"


def test_es_mensaje_de_escritura():
    d = Doc()
    assert not es_mensaje_de_escritura(create_sync_message(d))  # STEP1
    assert es_mensaje_de_escritura(create_update_message(b"\x00\x00"))
    assert not es_mensaje_de_escritura(b"")