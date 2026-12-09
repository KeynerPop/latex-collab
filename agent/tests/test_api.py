import pytest
from fastapi.testclient import TestClient

from agent import compile as comp
from agent.compile import Resultado
from agent.main import Config, crear_app

TOKEN = "token-de-prueba"
ORIGEN = "http://127.0.0.1:8000"
BODY = {"archivos": {"main.tex": "\\documentclass{article}"}, "principal": "main.tex"}
AUTH = {"Authorization": f"Bearer {TOKEN}"}


@pytest.fixture
def cliente():
    app = crear_app(Config(token=TOKEN, origenes=(ORIGEN,)))
    with TestClient(app, base_url="http://127.0.0.1:8765") as c:
        yield c


@pytest.fixture
def falso_compilar(monkeypatch):
    def falso(archivos, principal, motor, timeout, project_id=None):
        return Resultado(True, 0, b"%PDF-falso", "log", "salida", 5)

    monkeypatch.setattr("agent.main.compilar", falso)


def test_sin_token_401(cliente):
    assert cliente.post("/compile", json=BODY).status_code == 401


def test_token_incorrecto_401(cliente):
    r = cliente.post("/compile", json=BODY, headers={"Authorization": "Bearer otro"})
    assert r.status_code == 401


def test_origen_ajeno_403_aunque_tenga_token(cliente):
    r = cliente.post("/compile", json=BODY, headers={**AUTH, "Origin": "https://malo.example"})
    assert r.status_code == 403


def test_origen_null_403(cliente):
    r = cliente.post("/compile", json=BODY, headers={**AUTH, "Origin": "null"})
    assert r.status_code == 403


def test_host_ajeno_rechazado():
    app = crear_app(Config(token=TOKEN, origenes=(ORIGEN,)))
    with TestClient(app, base_url="http://malo.example:8765") as c:
        assert c.get("/health").status_code == 400  # protección frente a DNS rebinding


def test_preflight_permitido_y_ajeno(cliente):
    cab = {
        "Access-Control-Request-Method": "POST",
        "Access-Control-Request-Headers": "authorization",
    }
    ok = cliente.options("/compile", headers={"Origin": ORIGEN, **cab})
    assert ok.status_code == 200
    assert ok.headers["access-control-allow-origin"] == ORIGEN
    malo = cliente.options("/compile", headers={"Origin": "https://malo.example", **cab})
    assert "access-control-allow-origin" not in malo.headers


def test_compile_ok(cliente, falso_compilar):
    r = cliente.post("/compile", json=BODY, headers={**AUTH, "Origin": ORIGEN})
    assert r.status_code == 200
    # Fix 3: ahora devuelve PDF en streaming, no JSON
    assert r.headers["content-type"] == "application/pdf"
    assert r.headers["X-Compilation-Ok"] == "true"
    assert r.content.startswith(b"%PDF")


def test_compile_sin_origen_con_token_ok(cliente, falso_compilar):
    r = cliente.post("/compile", json=BODY, headers=AUTH)
    assert r.status_code == 200
    assert r.headers["content-type"] == "application/pdf"
    assert r.headers["X-Compilation-Ok"] == "true"


def test_nombre_malo_422(cliente):
    body = {"archivos": {"../x.tex": "", "main.tex": ""}, "principal": "main.tex"}
    r = cliente.post("/compile", json=body, headers=AUTH)
    assert r.status_code == 422


def test_motor_invalido_422(cliente):
    r = cliente.post("/compile", json={**BODY, "motor": "bash"}, headers=AUTH)
    assert r.status_code == 422


def test_ocupado_429(cliente, monkeypatch):
    monkeypatch.setattr(comp.shutil, "which", lambda _: "latexmk")
    assert comp._candado.acquire(blocking=False)
    try:
        assert cliente.post("/compile", json=BODY, headers=AUTH).status_code == 429
    finally:
        comp._candado.release()


def test_health_sin_token_pero_con_origen_valido(cliente):
    assert cliente.get("/health", headers={"Origin": ORIGEN}).status_code == 200
    assert cliente.get("/health", headers={"Origin": "https://malo.example"}).status_code == 403