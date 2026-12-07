from fastapi.testclient import TestClient

from agent.main import app


def test_health():
    r = TestClient(app, base_url="http://127.0.0.1:8765").get("/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"