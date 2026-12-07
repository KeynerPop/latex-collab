# Editor colaborativo de LaTeX con compilación local

Alternativa libre a Overleaf: edición simultánea en tiempo real, compilación en la
máquina de cada usuario y respaldo opcional en el GitHub del usuario.

> Estado: **fase 3 completada** (edición colaborativa con persistencia, agente local de
> compilación y visor PDF en la página). Ver `docs/propuesta_proyecto.tex` para la
> propuesta completa, el plan por fases y las decisiones de diseño (D1–D12).

## Qué funciona hoy

- Edición simultánea del mismo documento por varias personas, con cursores y presencia.
- Los documentos se guardan en SQLite y sobreviven a reinicios del servidor.
- Compilación local con `latexmk` (pdfLaTeX, XeLaTeX o LuaLaTeX) mediante un agente en
  `127.0.0.1`, y vista previa del PDF con PDF.js en la misma página.
- Registro de compilación y mensajes claros cuando el agente no está disponible, el token
  es inválido o la compilación falla.

Todavía **no** hay login ni permisos por proyecto (fases 4 y 5): por ahora todos entran
como editores.

## Estructura

| Carpeta   | Contenido |
|-----------|-----------|
| `server/` | Backend FastAPI: API, autenticación con GitHub, sincronización (pycrdt-websocket), SQLite |
| `agent/`  | Agente local que compila con `latexmk` (corre en la máquina de cada usuario) |
| `web/`    | JavaScript mínimo: editor CodeMirror 6 + Yjs y visor PDF.js |
| `docs/`   | Propuesta y documentación |

## Requisitos

- Python 3.11 o superior.
- [uv](https://docs.astral.sh/uv/) (recomendado) o `pip`.
- Una distribución de TeX con `latexmk` en el PATH (TeX Live o MiKTeX). Compruébalo con
  `latexmk -v`.

## Puesta en marcha (desarrollo)

Abre dos terminales en la raíz del repositorio.

**Terminal 1: servidor** (`http://127.0.0.1:8000`)

```bash
cd server
uv sync
uv run uvicorn app.main:app --reload
```

**Terminal 2: agente local** (`http://127.0.0.1:8765`)

```bash
cd agent
uv sync
uv run uvicorn agent.main:app --host 127.0.0.1 --port 8765
```

Al arrancar, el agente imprime un token:

```
Token del agente (pégalo en la página): ...
```

### Sin uv

Dentro de un entorno virtual:

```bash
# server
pip install fastapi "uvicorn[standard]" sqlmodel pycrdt pycrdt-websocket authlib httpx itsdangerous jinja2 cryptography
python -m uvicorn app.main:app --reload

# agent
pip install fastapi "uvicorn[standard]"
python -m uvicorn agent.main:app --host 127.0.0.1 --port 8765
```

### Comprobar que todo responde

```bash
curl http://127.0.0.1:8000/health   # servidor
curl http://127.0.0.1:8765/health   # agente (debe decir "latexmk_disponible": true)
```

## Uso

1. Abre `http://127.0.0.1:8000/` en el navegador. Usa exactamente esa dirección (o
   `http://localhost:8000/`): el agente solo acepta esos orígenes.
2. Pega el token del agente en el campo «Token del agente». Se recuerda solo en esa pestaña.
3. Escribe en el editor y pulsa **Compilar** (o `Ctrl+Enter`; en Mac, `⌘+Enter`).
4. Para probar la colaboración, abre la misma dirección en otra pestaña. Con `/?p=2` se abre
   otro proyecto.

El indicador «Agente» de la cabecera muestra si el agente está conectado y si tiene
`latexmk`.

## Configuración

Variables de entorno opcionales:

| Variable | Dónde | Para qué |
|----------|-------|----------|
| `LATEXCOLLAB_DB` | servidor | Ruta del archivo SQLite (por defecto `ydocs.db`) |
| `LATEXCOLLAB_AGENT_TOKEN` | agente | Token fijo, útil en desarrollo para no pegar uno nuevo cada vez |
| `LATEXCOLLAB_ORIGENES` | agente | Orígenes permitidos, separados por comas (por defecto `http://127.0.0.1:8000,http://localhost:8000`) |
| `LATEXCOLLAB_TIMEOUT` | agente | Tiempo máximo de compilación en segundos (por defecto 60) |

## Seguridad del agente

- Escucha solo en `127.0.0.1`, exige un token y acepta únicamente el origen de la app.
- Compila siempre con `-no-shell-escape` y `-norc`, y limita la lectura de archivos al
  directorio del proyecto.
- Valida los nombres de archivo, limita tamaño y cantidad, y cancela las compilaciones que
  superan el tiempo máximo.
- Compila proyectos de personas de confianza: un documento LaTeX es código.

## Pruebas y calidad

```bash
cd server && uv run pytest && uv run ruff check .
cd agent  && uv run pytest && uv run ruff check .
```

Las pruebas de compilación del agente necesitan `latexmk`; sin él se omiten. La CI instala
TeX Live para ejecutarlas.

## Contribuir

Lee `CONTRIBUTING.md`. Si eres un asistente de IA, lee primero `AGENTS.md`.

## Licencia

[PolyForm Noncommercial 1.0.0](LICENSE). Puedes usar, modificar y compartir el código
con fines **no comerciales** (personales, educativos, de investigación, organizaciones
sin fines de lucro, etc.). **No se permite lucrar con él.** El aviso de copyright
requerido está en `NOTICE`.

> Nota: esta licencia es *source-available*, no «código abierto» según la definición de
> la OSI. No obliga legalmente a publicar las modificaciones; ver `CONTRIBUTING.md`.