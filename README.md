# Editor colaborativo de LaTeX con compilación local

Alternativa libre a Overleaf: edición simultánea en tiempo real, compilación en la
máquina de cada usuario y respaldo opcional en el GitHub del usuario.

> Estado: **fase 1 (edición colaborativa con persistencia)**. Ver `docs/propuesta_proyecto.tex` para la
> propuesta completa, el plan por fases y las decisiones de diseño (D1–D12).

## Estructura

| Carpeta   | Contenido |
|-----------|-----------|
| `server/` | Backend FastAPI: API, autenticación con GitHub, sincronización (pycrdt-websocket), SQLite |
| `agent/`  | Agente local que compila con `latexmk` (corre en la máquina de cada usuario) |
| `web/`    | JavaScript mínimo: editor CodeMirror 6 + Yjs y visor PDF.js |
| `docs/`   | Propuesta y documentación |

## Puesta en marcha (desarrollo)

Requiere Python 3.11+ y [uv](https://docs.astral.sh/uv/) (o pip).

```bash
# Servidor
cd server && uv sync && uv run uvicorn app.main:app --reload

# Agente local (en otra terminal; requiere TeX Live con latexmk)
cd agent && uv sync && uv run uvicorn agent.main:app --host 127.0.0.1 --port 8765
```

Comprobar: `http://127.0.0.1:8000/health` (servidor) y `http://127.0.0.1:8765/health` (agente).


Probar la edición colaborativa (fase 1): con el servidor en marcha, abre
`http://127.0.0.1:8000/` en dos pestañas (o `/?p=2` para otro proyecto) y escribe en ambas.
Los documentos se guardan en `ydocs.db` (cambia la ruta con `LATEXCOLLAB_DB`).
Aún no hay login: todos entran como editores hasta la fase 4.

## Pruebas y calidad

```bash
cd server && uv run pytest && uv run ruff check .
cd agent  && uv run pytest && uv run ruff check .
```

## Contribuir

Lee `CONTRIBUTING.md`. Si eres un asistente de IA, lee primero `AGENTS.md`.

## Licencia

[PolyForm Noncommercial 1.0.0](LICENSE). Puedes usar, modificar y compartir el código
con fines **no comerciales** (personales, educativos, de investigación, organizaciones
sin fines de lucro, etc.). **No se permite lucrar con él.** El aviso de copyright
requerido está en `NOTICE`.

> Nota: esta licencia es *source-available*, no «código abierto» según la definición de
> la OSI. No obliga legalmente a publicar las modificaciones; ver `CONTRIBUTING.md`.
