"""Agente local de compilación (fase 2).

Seguridad (D10): escucha solo en 127.0.0.1, exige un token generado al iniciar, acepta solo
el origen de la app y solo los Host de loopback (frente a DNS rebinding).
"""
import os
import secrets
import shutil
import subprocess
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel
from starlette.middleware.trustedhost import TrustedHostMiddleware

from agent.compile import (
    AgenteOcupado,
    ArchivoInvalido,
    LatexmkNoDisponible,
    compilar,
)

PUERTO = 8765
ORIGENES_POR_DEFECTO = "http://127.0.0.1:8000,http://localhost:8000"


@dataclass
class Config:
    token: str = field(default_factory=lambda: secrets.token_urlsafe(32))
    origenes: tuple[str, ...] = ("http://127.0.0.1:8000", "http://localhost:8000")
    timeout: float = 60

    @classmethod
    def desde_entorno(cls) -> "Config":
        origenes = os.environ.get("LATEXCOLLAB_ORIGENES", ORIGENES_POR_DEFECTO)
        return cls(
            token=os.environ.get("LATEXCOLLAB_AGENT_TOKEN") or secrets.token_urlsafe(32),
            origenes=tuple(o.strip() for o in origenes.split(",") if o.strip()),
            timeout=float(os.environ.get("LATEXCOLLAB_TIMEOUT", "60")),
        )


class SolicitudCompilacion(BaseModel):
    archivos: dict[str, str]
    principal: str = "main.tex"
    motor: Literal["pdflatex", "xelatex", "lualatex"] = "pdflatex"
    project_id: str | None = None  # Fix 2: para cache persistente


def _latexmk_version() -> str | None:
    exe = shutil.which("latexmk")
    if not exe:
        return None
    try:
        out = subprocess.run(
            [exe, "-v"], check=False, capture_output=True, text=True, timeout=10
        )
        texto = (out.stdout or out.stderr).strip().splitlines()
        # latexmk imprime avisos de página de códigos antes; nos quedamos con la línea útil.
        for linea in texto:
            if linea.startswith("Latexmk"):
                return linea
        return texto[0] if texto else None
    except (OSError, subprocess.TimeoutExpired):
        return None


def crear_app(config: Config | None = None) -> FastAPI:
    config = config or Config.desde_entorno()

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        print(f"\nToken del agente (pégalo en la página): {config.token}\n", flush=True)
        yield

    app = FastAPI(title="LaTeX Collab Agent", lifespan=lifespan)
    app.state.config = config

    def exigir_token(authorization: Annotated[str | None, Header()] = None) -> None:
        esperado = f"Bearer {config.token}"
        if authorization is None or not secrets.compare_digest(authorization, esperado):
            raise HTTPException(status_code=401, detail="token inválido")

    @app.middleware("http")
    async def validar_origen(request: Request, call_next):
        origen = request.headers.get("origin")
        if origen is not None and origen not in config.origenes:
            return JSONResponse({"detail": "origen no permitido"}, status_code=403)
        return await call_next(request)

    # El último middleware añadido es el más externo: CORS responde primero a los preflight.
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(config.origenes),
        allow_methods=["GET", "POST"],
        allow_headers=["Authorization", "Content-Type"],
    )

    @app.get("/health")
    def health() -> dict:
        version = _latexmk_version()
        return {"status": "ok", "latexmk": version, "latexmk_disponible": version is not None}

    @app.post("/compile", dependencies=[Depends(exigir_token)])
    def compile_(solicitud: SolicitudCompilacion):
        try:
            resultado = compilar(
                solicitud.archivos,
                solicitud.principal,
                solicitud.motor,
                config.timeout,
                solicitud.project_id,
            )
        except ArchivoInvalido as e:
            raise HTTPException(status_code=422, detail=str(e)) from e
        except AgenteOcupado as e:
            raise HTTPException(status_code=429, detail=str(e)) from e
        except LatexmkNoDisponible as e:
            raise HTTPException(status_code=503, detail=str(e)) from e

        # Fix 3: stream PDF directamente solo si ok=True; si ok=False devolver JSON con errores
        if resultado.ok and resultado.pdf:
            headers = {
                "X-Compilation-Time-Ms": str(resultado.tiempo_ms),
                "X-Compilation-Ok": "true",
                "X-Compilation-Returncode": str(resultado.returncode or ""),
                "X-Compilation-Problemas": str(len(resultado.problemas or [])),
            }
            if resultado.tiempo_agotado:
                headers["X-Compilation-Timeout"] = "true"
            return StreamingResponse(
                iter([resultado.pdf]),
                media_type="application/pdf",
                headers=headers,
            )

        # Sin PDF o compilación fallida: JSON con detalles
        return resultado.a_dict()

    return app


app = crear_app()


def run() -> None:
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=PUERTO)


if __name__ == "__main__":
    run()