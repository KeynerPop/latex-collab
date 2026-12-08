"""Autenticación con GitHub (OAuth) usando Authlib (fase 5)."""
from authlib.integrations.starlette_client import OAuth
from starlette.config import Config as StarletteConfig

from app.config import settings

# Configuración de OAuth para GitHub
starlette_config = StarletteConfig(environ={
    "GITHUB_CLIENT_ID": settings.github_client_id,
    "GITHUB_CLIENT_SECRET": settings.github_client_secret,
})

oauth = OAuth(starlette_config)

oauth.register(
    name="github",
    client_id=settings.github_client_id,
    client_secret=settings.github_client_secret,
    access_token_url="https://github.com/login/oauth/access_token",
    access_token_params=None,
    authorize_url="https://github.com/login/oauth/authorize",
    authorize_params={"scope": "read:user user:email"},
    api_base_url="https://api.github.com/",
    client_kwargs={"token_endpoint_auth_method": "client_secret_post"},
)


async def obtener_usuario_github(token: dict) -> dict:
    """Obtiene la información del usuario de GitHub usando el token de acceso."""
    resp = await oauth.github.get("user", token=token)
    resp.raise_for_status()
    user_data = resp.json()

    # Obtener email si no está en el perfil público
    if not user_data.get("email"):
        resp = await oauth.github.get("user/emails", token=token)
        resp.raise_for_status()
        emails = resp.json()
        primary_email = next(
            (e["email"] for e in emails if e.get("primary") and e.get("verified")), None
        )
        if primary_email:
            user_data["email"] = primary_email

    return user_data