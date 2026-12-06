"""Agente local. Fase 0: solo /health. El endpoint /compile se implementa en la fase 2.

Recordatorio de seguridad (D10): escuchar solo en 127.0.0.1, exigir token y
validar el origen de las peticiones. Compilar SIN --shell-escape por defecto.
"""
import shutil
import subprocess

from fastapi import FastAPI

app = FastAPI(title="LaTeX Collab Agent")


def _latexmk_version() -> str | None:
    exe = shutil.which("latexmk")
    if not exe:
        return None
    try:
        out = subprocess.run(
            [exe, "-v"], check=False, capture_output=True, text=True, timeout=10
        )
        lines = (out.stdout or out.stderr).strip().splitlines()
        return lines[0] if lines else None
    except (OSError, subprocess.TimeoutExpired):
        return None

@app.get("/health")
def health() -> dict:
    version = _latexmk_version()
    return {"status": "ok", "latexmk": version, "latexmk_disponible": version is not None}


def run() -> None:
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8765)
