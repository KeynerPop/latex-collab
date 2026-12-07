"""Tests para la API REST (fase 4)."""
import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlmodel import SQLModel

from app.main import app
from app.models import Role, User, Project, Membership
from app.database import obtener_sesion, get_engine, set_engine
from app.sync.rooms import AlmacenProyectos


@pytest_asyncio.fixture(autouse=True)
async def db_limpia(tmp_path, monkeypatch):
    # Usar base de datos temporal para tests
    test_db = tmp_path / "test.db"
    monkeypatch.setenv("LATEXCOLLAB_DB", str(test_db))

    # Recrear engine y tablas en el mismo event loop que el test
    from sqlalchemy.ext.asyncio import create_async_engine
    from sqlalchemy.pool import NullPool
    import app.database as db_module

    new_engine = create_async_engine(
        f"sqlite+aiosqlite:///{test_db}", echo=False, poolclass=NullPool
    )
    set_engine(new_engine)

    # Crear tablas directamente en este event loop
    async with new_engine.begin() as conn:
        await conn.run_sync(SQLModel.metadata.create_all)

    yield

    await new_engine.dispose()


def crear_cookie_sesion(user_id: int) -> str:
    """Crea una cookie de sesión válida para el usuario dado."""
    import json
    import base64
    from itsdangerous import TimestampSigner

    SECRET_KEY = "dev-secret-change-in-production"
    signer = TimestampSigner(SECRET_KEY)
    session_json = json.dumps({"user_id": user_id})
    session_b64 = base64.b64encode(session_json.encode()).decode()
    cookie_value = signer.sign(session_b64.encode()).decode()
    return cookie_value


async def _crear_usuario_en_bd(user_id: int, github_id: int = 12345):
    """Crea un usuario directamente en la BD de test."""
    async with obtener_sesion() as session:
        user = User(
            id=user_id,
            github_id=github_id,
            login=f"user{user_id}",
            display_name=f"Usuario {user_id}",
        )
        session.add(user)
        await session.commit()
        await session.refresh(user)
    return user


async def _crear_proyecto_en_bd(project_id: int, owner_id: int, name: str = "Test"):
    """Crea un proyecto directamente en la BD de test."""
    async with obtener_sesion() as session:
        project = Project(id=project_id, owner_id=owner_id, name=name)
        session.add(project)
        membership = Membership(user_id=owner_id, project_id=project_id, role=Role.owner)
        session.add(membership)
        await session.commit()
        await session.refresh(project)
    return project


async def _add_membership(user_id: int, project_id: int, role: Role):
    async with obtener_sesion() as session:
        membership = Membership(user_id=user_id, project_id=project_id, role=role)
        session.add(membership)
        await session.commit()


@pytest_asyncio.fixture
async def async_client(db_limpia):
    """Cliente HTTP asíncrono para tests."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield client


@pytest_asyncio.fixture
async def authenticated_user(async_client):
    """Crea un usuario autenticado y devuelve (client, user_id)."""
    await _crear_usuario_en_bd(1, 12345)
    cookie = crear_cookie_sesion(1)
    async_client.cookies.set("session", cookie)
    return async_client, 1


def test_lista_proyectos_sin_autenticar():
    from fastapi.testclient import TestClient
    with TestClient(app) as client:
        response = client.get("/api/proyectos")
        assert response.status_code == 401


@pytest.mark.asyncio
async def test_crear_proyecto_y_listar(db_limpia, authenticated_user):
    client, user_id = authenticated_user
    response = await client.post("/api/proyectos", json={"name": "Mi Proyecto"})
    assert response.status_code == 200
    data = response.json()
    assert data["name"] == "Mi Proyecto"
    assert data["role"] == "owner"
    project_id = data["id"]

    response = await client.get("/api/proyectos")
    assert response.status_code == 200
    proyectos = response.json()
    assert len(proyectos) == 1
    assert proyectos[0]["id"] == project_id
    assert proyectos[0]["name"] == "Mi Proyecto"
    assert proyectos[0]["role"] == "owner"


@pytest.mark.asyncio
async def test_crear_proyecto_sin_nombre_falla(db_limpia, authenticated_user):
    client, _ = authenticated_user
    response = await client.post("/api/proyectos", json={"name": ""})
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_obtener_proyecto_propio(db_limpia, authenticated_user):
    client, _ = authenticated_user
    await _crear_proyecto_en_bd(1, 1, "Proyecto Existente")
    response = await client.get("/api/proyectos/1")
    assert response.status_code == 200
    data = response.json()
    assert data["name"] == "Proyecto Existente"
    assert data["role"] == "owner"


@pytest.mark.asyncio
async def test_obtener_proyecto_ajeno_falla(db_limpia, authenticated_user):
    client, _ = authenticated_user
    await _crear_usuario_en_bd(2, 67890)
    await _crear_proyecto_en_bd(1, 1, "Proyecto de User 1")
    # Cambiar a user 2
    cookie = crear_cookie_sesion(2)
    client.cookies.set("session", cookie)

    response = await client.get("/api/proyectos/1")
    assert response.status_code == 403


@pytest.mark.asyncio
async def test_crear_invitacion(db_limpia, authenticated_user):
    client, _ = authenticated_user
    await _crear_proyecto_en_bd(1, 1, "Mi Proyecto")
    response = await client.post("/api/proyectos/1/invitaciones", json={"role": "editor"})
    assert response.status_code == 200
    data = response.json()
    assert "token" in data
    assert data["role"] == "editor"
    assert data["url"].startswith("/invitar/")


@pytest.mark.asyncio
async def test_crear_invitacion_sin_permiso_falla(db_limpia, authenticated_user):
    client, _ = authenticated_user
    await _crear_usuario_en_bd(2, 67890)
    await _crear_proyecto_en_bd(1, 1, "Proyecto de User 1")
    await _add_membership(2, 1, Role.viewer)
    # Cambiar a user 2
    cookie = crear_cookie_sesion(2)
    client.cookies.set("session", cookie)

    response = await client.post("/api/proyectos/1/invitaciones", json={"role": "editor"})
    assert response.status_code == 403


@pytest.mark.asyncio
async def test_ver_invitacion_publica(db_limpia, authenticated_user):
    client, _ = authenticated_user
    await _crear_proyecto_en_bd(1, 1, "Mi Proyecto")
    response = await client.post("/api/proyectos/1/invitaciones", json={"role": "viewer"})
    token = response.json()["token"]

    # Ver invitación sin autenticar (usar cliente nuevo sin cookies)
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as anon_client:
        response = await anon_client.get(f"/api/invitaciones/{token}")
    assert response.status_code == 200
    data = response.json()
    assert data["project_name"] == "Mi Proyecto"
    assert data["role"] == "viewer"


@pytest.mark.asyncio
async def test_aceptar_invitacion(db_limpia, authenticated_user):
    client, _ = authenticated_user
    await _crear_proyecto_en_bd(1, 1, "Mi Proyecto")
    response = await client.post("/api/proyectos/1/invitaciones", json={"role": "editor"})
    token = response.json()["token"]

    # Crear user 2 y autenticar
    await _crear_usuario_en_bd(2, 67890)
    cookie = crear_cookie_sesion(2)
    client.cookies.set("session", cookie)

    response = await client.post(f"/api/invitaciones/{token}/aceptar")
    assert response.status_code == 200
    data = response.json()
    assert data["project_id"] == 1
    assert data["role"] == "editor"

    # Verificar que ahora user 2 tiene acceso
    response = await client.get("/api/proyectos/1")
    assert response.status_code == 200
    assert response.json()["role"] == "editor"