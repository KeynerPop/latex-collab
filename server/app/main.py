"""Punto de entrada del servidor. Fase 0: solo comprobación de salud."""
from fastapi import FastAPI

app = FastAPI(title="LaTeX Collab Server")


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}
