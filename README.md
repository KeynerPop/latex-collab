# Editor colaborativo de LaTeX con compilación local

Alternativa libre a Overleaf: edición simultánea en tiempo real, compilación en la
máquina de cada usuario y respaldo opcional en el GitHub del usuario.

> Estado: **fase 7 completada** (sidebar archivos/historial, historial tiempo real SSE,
> compilación optimizada) + landing page y correcciones (OAuth localhost, membresías
> únicas, borrado con redirect, errores de compilación en JSON). Ver
> `docs/propuesta_proyecto.tex` para la propuesta completa,
> el plan por fases y las decisiones de diseño (D1–D12).

## Qué funciona hoy

- **Edición colaborativa en tiempo real**: varias personas editan el mismo documento
  simultáneamente, con cursores y presencia visibles (Yjs + pycrdt-websocket).
- **Persistencia en SQLite**: los documentos sobreviven a reinicios del servidor.
- **Compilación local optimizada**: cada usuario compila con su propio TeX Live
  (`latexmk`) mediante un agente en `127.0.0.1:8765`; PDF.js muestra el resultado en la
  misma página.
  - **Cache persistente** por proyecto+motor (reusa `.aux`, `.toc`, `.bbl`).
  - **Dos pasadas**: draftmode con motor TeX directo (~40% más rápido) + final con latexmk.
  - **Streaming PDF** con metadata en headers HTTP (tiempo, éxito, errores, timeout);
    si la compilación falla se devuelve JSON con los detalles, no un PDF roto.
- **Modelo de datos y permisos (fase 4)**:
  - Usuarios, proyectos, membresías (owner / editor / viewer), invitaciones con rol,
    expiración y límite de usos.
  - Verificación de permisos en el **handshake WebSocket** (lector no puede escribir,
    se descarta en el servidor — D7).
  - API REST: listar/crear proyectos, crear/ver/aceptar invitaciones.
- **Login con GitHub y sesiones (fase 5)**:
  - OAuth 2.0 con GitHub, cookie de sesión firmada.
  - Página «Mis proyectos» con rol, repo GitHub y fecha de creación.
  - Creación de proyectos desde la UI.
  - Ver invitaciones públicas y aceptarlas.
- **Sidebar colapsable + historial tiempo real (fase 7)**:
  - Layout 3 paneles: sidebar | editor | PDF preview (grid CSS).
  - Pestañas **Archivos** (árbol desde Y.Doc) y **Historial**.
  - Historial con fetch inicial + SSE (`/api/proyectos/{id}/history/stream`) auto-reconnect.
  - Modal detalle al click: diffs línea a línea (ediciones) o info estructurada (compilaciones).
  - Evento "edición" debounced 1.5s en cliente + POST `/history` en servidor.
- **Landing page en `/`**: portada con hero, sección «Cómo funciona» y CTA de login
  (`/auth/login`); «Mis proyectos» sigue en `/proyectos`.
- **Correcciones post-fase 7**:
  - OAuth GitHub: redirección automática a `localhost` si se accede por `127.0.0.1`
    (evita mismatch de cookie/callback).
  - Membresías únicas: constraint `UNIQUE(user_id, project_id)` evita duplicados.
  - Borrado de proyecto: redirige a `/proyectos` con flash message (no JSON).
- **Seguridad del agente** (D10): token aleatorio, solo `127.0.0.1`, CORS estricto,
  sin `shell-escape`, validación de nombres y tamaños, timeout configurable.

Pendiente: respaldo en GitHub (fase 8+).

## Estructura

| Carpeta   | Contenido |
|-----------|-----------|
| `server/` | Backend FastAPI: API, sincronización (pycrdt-websocket), SQLite, invitaciones, permisos |
| `agent/`  | Agente local que compila con `latexmk` (corre en la máquina de cada usuario) |
| `web/`    | JavaScript mínimo: editor CodeMirror 6 + Yjs y visor PDF.js |
| `docs/`   | Propuesta y documentación |

## Requisitos

- Python 3.11 o superior.
- [uv](https://docs.astral.sh/uv/) (recomendado) o `pip`.
- Una distribución de TeX con `latexmk` en el PATH (TeX Live o MiKTeX). Compruébalo con
  `latexmk -v`.

## Puesta en marcha (desarrollo)

Abre **tres terminales** en la raíz del repositorio (o dos si usas el modo desarrollo).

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

### Modo desarrollo (sin login GitHub)

Por defecto `LATEXCOLLAB_DEV=1` permite entrar como editor sin autenticar.
Para exigir login real (fase 5 implementada), pon `LATEXCOLLAB_DEV=0`.

### Sin uv

Dentro de un entorno virtual:

```bash
# server
pip install fastapi "uvicorn[standard]" sqlmodel pycrdt pycrdt-websocket authlib httpx itsdangerous jinja2 cryptography aiosqlite greenlet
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

1. Abre `http://localhost:8000/` en el navegador.
   > **Importante para OAuth GitHub:** usa `http://localhost:8000/` (no `127.0.0.1:8000`).
   > El callback URL registrado en GitHub App settings es `http://localhost:8000/auth/github/callback`.
   > El agente acepta ambos orígenes (`localhost` y `127.0.0.1`).
2. **Modo desarrollo** (`LATEXCOLLAB_DEV=1`, por defecto):
   - Entra directamente como editor sin autenticar.
   - Pega el token del agente en el campo «Token del agente». Se recuerda solo en esa pestaña.
3. **Modo producción** (`LATEXCOLLAB_DEV=0`):
   - Pulsa «Iniciar sesión con GitHub» y autoriza la aplicación.
   - Verás la lista «Mis proyectos» con tu rol y repositorio vinculado.
   - Crea proyectos nuevos desde el botón «Nuevo proyecto».
   - Acepta invitaciones desde su enlace público.
4. Escribe en el editor y pulsa **Compilar** (o `Ctrl+Enter`; en Mac, `⌘+Enter`).
5. Para probar la colaboración, abre la misma dirección en otra pestaña/sesión.
   Con `/?p=2` se abre otro proyecto.
6. (Fase 4) Crea invitaciones vía API para dar acceso `editor` o `viewer` a otros usuarios.

El indicador «Agente» de la cabecera muestra si el agente está conectado y si tiene
`latexmk`.

## API REST (fases 4, 5 y 7)

| Método | Endpoint | Descripción |
|--------|----------|-------------|
| `GET`  | `/auth/github` | Iniciar login GitHub (redirige a GitHub) |
| `GET`  | `/auth/github/callback` | Callback de GitHub (crea sesión) |
| `POST` | `/auth/logout` | Cerrar sesión |
| `GET`  | `/proyectos` | Página «Mis proyectos» (HTML) |
| `GET`  | `/proyectos/nuevo` | Formulario nuevo proyecto (HTML) |
| `POST` | `/proyectos/nuevo` | Crear proyecto (HTML redirect) |
| `GET`  | `/invitaciones/{token}` | Ver invitación (HTML) |
| `POST` | `/invitaciones/{token}/aceptar` | Aceptar invitación (HTML redirect) |
| `GET`  | `/api/proyectos` | Lista proyectos del usuario autenticado |
| `POST` | `/api/proyectos` | Crea un proyecto (usuario → owner) |
| `GET`  | `/api/proyectos/{id}` | Detalle del proyecto (si tienes acceso) |
| `POST` | `/api/proyectos/{id}/invitaciones` | Crea invitación (owner/editor) |
| `GET`  | `/api/invitaciones/{token}` | Ver invitación (público) |
| `POST` | `/api/invitaciones/{token}/aceptar` | Aceptar invitación y unirse al proyecto |
| `GET`  | `/api/proyectos/{id}/history` | Historial paginado del proyecto |
| `GET`  | `/api/proyectos/{id}/history/stream` | SSE: eventos historial tiempo real |
| `POST` | `/api/proyectos/{id}/history` | Crear evento (edición/compilación) |

Autenticación: cookie de sesión firmada (`session`). En desarrollo (`LATEXCOLLAB_DEV=1`)
no se requiere.

## Configuración

Variables de entorno opcionales:

| Variable | Dónde | Para qué |
|----------|-------|----------|
| `LATEXCOLLAB_DB` | servidor | Ruta del archivo SQLite (por defecto `latex_collab.db`) |
| `LATEXCOLLAB_DEV` | servidor | `1` = modo desarrollo (sin login), `0` = exigir autenticación |
| `LATEXCOLLAB_AGENT_TOKEN` | agente | Token fijo, útil en desarrollo para no pegar uno nuevo cada vez |
| `LATEXCOLLAB_ORIGENES` | agente | Orígenes permitidos, separados por comas (por defecto `http://127.0.0.1:8000,http://localhost:8000`) |
| `LATEXCOLLAB_TIMEOUT` | agente | Tiempo máximo de compilación en segundos (por defecto 60) |
| `LATEXCOLLAB_CACHE_DIR` | agente | Directorio base cache persistente (por defecto `$TEMP/latex-collab-cache`) |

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

**Estado actual (server):**
- ✅ **19 tests pasando** (`pytest`)
- ✅ **0 errores** (`ruff check .`)

**Estado actual (agent):**
- ✅ **60 tests pasando** (`pytest`)
- ✅ **0 errores** (`ruff check .`)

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