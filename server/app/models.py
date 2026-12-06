"""Modelo de datos inicial (ver propuesta, sección «Modelo de datos inicial»)."""
from datetime import datetime, timezone
from enum import Enum

from sqlmodel import Field, SQLModel


def _now() -> datetime:
    return datetime.now(timezone.utc)


class Role(str, Enum):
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
