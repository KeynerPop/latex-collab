"""Modelo de datos inicial (ver propuesta, sección «Modelo de datos inicial»)."""
from datetime import UTC, datetime
from enum import StrEnum

from sqlmodel import Field, SQLModel, UniqueConstraint


def _now() -> datetime:
    return datetime.now(UTC)


class Role(StrEnum):
    owner = "owner"
    editor = "editor"
    viewer = "viewer"


class User(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    github_id: int = Field(unique=True, index=True)
    login: str
    display_name: str | None = None
    avatar_url: str | None = None
    created_at: datetime = Field(default_factory=_now)


class Project(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    owner_id: int = Field(foreign_key="user.id")
    name: str
    github_repo: str | None = None  # opcional: "usuario/repositorio"
    created_at: datetime = Field(default_factory=_now)


class Membership(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="user.id", index=True)
    project_id: int = Field(foreign_key="project.id", index=True)
    role: Role

    # Evita membresías duplicadas (mismo usuario en mismo proyecto)
    __table_args__ = (UniqueConstraint("user_id", "project_id", name="uq_membership_user_project"),)


class Invite(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    project_id: int = Field(foreign_key="project.id", index=True)
    token: str = Field(unique=True, index=True)
    role: Role
    expires_at: datetime | None = None
    max_uses: int | None = None
    uses: int = 0


class GithubLink(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="user.id", index=True)
    installation_id: int | None = None
    token_cifrado: str | None = None  # cifrado con Fernet
    expira_en: datetime | None = None


class EventoTipo(StrEnum):
    edicion = "edicion"
    compilacion = "compilacion"
    invitacion = "invitacion"
    github_save = "github_save"


class Evento(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    project_id: int = Field(foreign_key="project.id", index=True)
    user_id: int = Field(foreign_key="user.id", index=True)
    tipo: EventoTipo
    archivo: str | None = None
    datos_json: str | None = None  # JSON string
    timestamp: datetime = Field(default_factory=_now, index=True)
