"""Capa de base de datos: motor, sesión y creación de tablas (fase 5+)."""
from contextlib import asynccontextmanager

from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine
from sqlmodel import SQLModel
from sqlmodel.ext.asyncio.session import AsyncSession

from app.config import settings
from app.models import Evento, EventoTipo, Invite, Membership, Project, Role, User

_engine: AsyncEngine | None = None


def get_engine() -> AsyncEngine:
    """Obtiene el motor de base de datos, creándolo si no existe."""
    global _engine
    if _engine is None:
        _engine = create_async_engine(settings.database_url, echo=False)
    return _engine


def set_engine(engine: AsyncEngine) -> None:
    """Sustituye el motor (para pruebas)."""
    global _engine
    _engine = engine


async def crear_tablas() -> None:
    """Crea todas las tablas definidas en los modelos SQLModel."""
    engine = get_engine()
    async with engine.begin() as conn:
        await conn.run_sync(SQLModel.metadata.create_all)


@asynccontextmanager
async def obtener_sesion() -> AsyncSession:
    """Provee una sesión de base de datos para una petición."""
    engine = get_engine()
    # expire_on_commit=False evita MissingGreenlet al acceder a atributos tras commit
    async with AsyncSession(engine, expire_on_commit=False) as session:
        yield session


async def get_user_by_github_id(session: AsyncSession, github_id: int):
    """Busca un usuario por su GitHub ID."""
    from sqlmodel import select

    result = await session.exec(select(User).where(User.github_id == github_id))
    return result.first()


async def get_or_create_user(
    session: AsyncSession,
    github_id: int,
    login: str,
    display_name: str | None,
    avatar_url: str | None,
) -> User:
    """Obtiene o crea un usuario desde datos de GitHub."""
    user = await get_user_by_github_id(session, github_id)
    if user is None:
        user = User(
            github_id=github_id,
            login=login,
            display_name=display_name,
            avatar_url=avatar_url,
        )
        session.add(user)
        await session.commit()
        await session.refresh(user)
    else:
        # Actualizar datos que puedan haber cambiado
        user.login = login
        user.display_name = display_name
        user.avatar_url = avatar_url
        await session.commit()
        await session.refresh(user)
    return user


async def get_user_projects(session: AsyncSession, user_id: int):
    """Obtiene todos los proyectos donde el usuario tiene membresía."""
    from sqlmodel import select

    result = await session.exec(
        select(Project, Membership.role)
        .join(Membership, Project.id == Membership.project_id)
        .where(Membership.user_id == user_id)
        .distinct(Project.id)
    )
    return result.all()


async def get_project_with_membership(
    session: AsyncSession, project_id: int, user_id: int
):
    """Obtiene un proyecto y el rol del usuario en él."""
    from sqlmodel import select

    result = await session.exec(
        select(Project, Membership.role)
        .join(Membership, Project.id == Membership.project_id)
        .where(Project.id == project_id, Membership.user_id == user_id)
    )
    return result.first()


async def create_project(session: AsyncSession, owner_id: int, name: str):
    """Crea un nuevo proyecto con el usuario como owner."""
    from app.models import Membership, Project, Role

    project = Project(owner_id=owner_id, name=name)
    session.add(project)
    await session.commit()
    await session.refresh(project)

    membership = Membership(user_id=owner_id, project_id=project.id, role=Role.owner)
    session.add(membership)
    await session.commit()
    await session.refresh(membership)

    return project


async def create_invite(
    session: AsyncSession,
    project_id: int,
    role: Role,
    expires_at=None,
    max_uses=None,
):
    """Crea una invitación para un proyecto."""
    import secrets

    from app.models import Invite

    token = secrets.token_urlsafe(24)
    invite = Invite(
        project_id=project_id,
        token=token,
        role=role,
        expires_at=expires_at,
        max_uses=max_uses,
    )
    session.add(invite)
    await session.commit()
    await session.refresh(invite)
    return invite


async def get_invite(session: AsyncSession, token: str):
    """Obtiene una invitación por su token."""
    from sqlmodel import select

    result = await session.exec(select(Invite).where(Invite.token == token))
    return result.first()


async def use_invite(session: AsyncSession, invite: "Invite", user_id: int) -> bool:
    """Registra el uso de una invitación y añade al usuario al proyecto."""
    from sqlmodel import select

    from app.models import Membership

    # Verificar si ya es miembro
    existing = await session.exec(
        select(Membership).where(
            Membership.user_id == user_id, Membership.project_id == invite.project_id
        )
    )
    if existing.first():
        return False  # Ya es miembro

    membership = Membership(user_id=user_id, project_id=invite.project_id, role=invite.role)
    session.add(membership)

    invite.uses += 1
    session.add(invite)
    await session.commit()
    return True


async def get_membership_role(
    session: AsyncSession, project_id: int, user_id: int
) -> Role | None:
    """Obtiene el rol de un usuario en un proyecto."""
    from sqlmodel import select

    result = await session.exec(
        select(Membership.role).where(
            Membership.project_id == project_id, Membership.user_id == user_id
        )
    )
    return result.first()


async def delete_project(session: AsyncSession, project_id: int) -> None:
    """Elimina un proyecto y sus relaciones (CASCADE en BD hace el resto)."""
    project = await session.get(Project, project_id)
    if project:
        await session.delete(project)
        await session.commit()


async def create_evento(
    session: AsyncSession,
    project_id: int,
    user_id: int,
    tipo: EventoTipo,
    archivo: str | None = None,
    datos: dict | None = None,
) -> Evento:
    """Registra un evento en el historial del proyecto."""
    import json

    evento = Evento(
        project_id=project_id,
        user_id=user_id,
        tipo=tipo,
        archivo=archivo,
        datos_json=json.dumps(datos) if datos else None,
    )
    session.add(evento)
    await session.commit()
    await session.refresh(evento)
    return evento


async def get_eventos(
    session: AsyncSession,
    project_id: int,
    limit: int = 50,
    offset: int = 0,
):
    """Obtiene eventos del proyecto, paginados (más recientes primero)."""
    from sqlmodel import select

    result = await session.exec(
        select(Evento)
        .where(Evento.project_id == project_id)
        .order_by(Evento.timestamp.desc())
        .limit(limit)
        .offset(offset)
    )
    return result.all()