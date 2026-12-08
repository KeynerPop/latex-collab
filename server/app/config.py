"""Configuración de la aplicación (fase 5+)."""
from functools import lru_cache

from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    # Base de datos
    database_url: str = "sqlite+aiosqlite:///./latex_collab.db"

    # Sesiones
    secret_key: str = "dev-secret-change-in-production"
    session_max_age: int = 30 * 24 * 3600  # 30 días

    # GitHub OAuth
    github_client_id: str = ""
    github_client_secret: str = ""
    github_callback_url: str = "http://localhost:8000/auth/github/callback"

    # Agente local
    agent_url: str = "http://127.0.0.1:8765"
    agent_allowed_origins: str = "http://127.0.0.1:8000,http://localhost:8000"

    # Desarrollo
    dev_mode: bool = True

    class Config:
        env_file = ".env"
        env_file_encoding = "utf-8"
        extra = "ignore"


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()