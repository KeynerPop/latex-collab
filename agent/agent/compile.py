"""Compilación local con latexmk (fase 2, D1 y D10).

Seguridad:
- Nunca se usa shell: el comando es una lista de argumentos.
- Siempre ``-no-shell-escape`` y ``-norc`` (latexmk ejecutaría un ``latexmkrc`` del proyecto,
  que es código Perl arbitrario).
- Los nombres de archivo vienen de la red: se validan antes de escribir nada en disco.
- Hay límite de tiempo (se mata todo el árbol de procesos) y solo se compila uno a la vez.
"""
import base64
import hashlib
import os
import shutil
import signal
import subprocess
import tempfile
import threading
import time
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from agent.logparser import Problema, parsear_log

MOTORES = {"pdflatex": "-pdf", "xelatex": "-xelatex", "lualatex": "-lualatex"}
# Motor TeX directo para la pasada draftmode (Fix 1: evita bug de latexmk con MiKTeX)
TEX_ENGINES = {"pdflatex": "pdflatex", "xelatex": "xelatex", "lualatex": "lualatex"}

EXTENSIONES_PERMITIDAS = {
    ".tex", ".bib", ".sty", ".cls", ".bst", ".cfg", ".def", ".clo", ".ldf", ".fd",
    ".bbx", ".cbx", ".lbx", ".tikz", ".txt", ".csv", ".dat",
}  # fmt: skip
NOMBRES_PROHIBIDOS = {"latexmkrc", ".latexmkrc"}
RESERVADOS_WINDOWS = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}  # fmt: skip

MAX_ARCHIVOS = 200
MAX_BYTES_TOTAL = 5 * 1024 * 1024
MAX_LOG = 1024 * 1024
MAX_SALIDA = 20_000

# Cache persistente para directorios de compilación (Fix 2)
_CACHE_BASE = Path(
    os.environ.get("LATEXCOLLAB_CACHE_DIR", tempfile.gettempdir())
) / "latex-collab-cache"
_CACHE_LOCK = threading.Lock()


def _cache_dir(project_id: str, motor: str) -> Path:
    """Directorio de cache persistente por proyecto+motor."""
    _CACHE_BASE.mkdir(parents=True, exist_ok=True)
    # Hash corto del project_id para nombre de directorio seguro
    key = hashlib.sha256(f"{project_id}:{motor}".encode()).hexdigest()[:16]
    return _CACHE_BASE / key


class ArchivoInvalido(ValueError):
    """Un nombre de archivo o el conjunto de archivos no es aceptable."""


class AgenteOcupado(RuntimeError):
    """Ya hay una compilación en curso."""


class LatexmkNoDisponible(RuntimeError):
    """No se encontró latexmk en el PATH."""


@dataclass
class Resultado:
    ok: bool
    returncode: int | None
    pdf: bytes | None
    log: str
    salida: str
    tiempo_ms: int
    tiempo_agotado: bool = False
    problemas: list[Problema] = None

    def a_dict(self) -> dict:
        return {
            "ok": self.ok,
            "returncode": self.returncode,
            "pdf_base64": base64.b64encode(self.pdf).decode() if self.pdf else None,
            "log": self.log,
            "salida": self.salida,
            "tiempo_ms": self.tiempo_ms,
            "tiempo_agotado": self.tiempo_agotado,
            "shell_escape": False,
            "problemas": [p.a_dict() for p in (self.problemas or [])],
        }


def validar_nombre(nombre: str) -> PurePosixPath:
    """Devuelve la ruta relativa segura o lanza ArchivoInvalido."""
    if not nombre or len(nombre) > 200:
        raise ArchivoInvalido("nombre vacío o demasiado largo")
    if "\x00" in nombre or "\\" in nombre or ":" in nombre or nombre.startswith("/"):
        raise ArchivoInvalido(f"nombre no permitido: {nombre!r}")
    ruta = PurePosixPath(nombre)
    for parte in ruta.parts:
        if parte in ("", ".", "..") or parte.startswith(".") or parte != parte.rstrip(" ."):
            raise ArchivoInvalido(f"nombre no permitido: {nombre!r}")
        if parte.split(".")[0].upper() in RESERVADOS_WINDOWS:
            raise ArchivoInvalido(f"nombre reservado: {nombre!r}")
    if ruta.name.lower() in NOMBRES_PROHIBIDOS:
        raise ArchivoInvalido(f"nombre prohibido: {nombre!r}")
    if ruta.suffix.lower() not in EXTENSIONES_PERMITIDAS:
        raise ArchivoInvalido(f"extensión no permitida: {nombre!r}")
    return ruta


def validar_archivos(archivos: dict[str, str]) -> None:
    """Valida cantidad, tamaño y nombres sin tocar el disco."""
    if len(archivos) > MAX_ARCHIVOS:
        raise ArchivoInvalido(f"demasiados archivos (máximo {MAX_ARCHIVOS})")
    if sum(len(c.encode()) for c in archivos.values()) > MAX_BYTES_TOTAL:
        raise ArchivoInvalido("el proyecto supera el tamaño máximo")
    for nombre in archivos:
        validar_nombre(nombre)


def escribir_archivos(directorio: Path, archivos: dict[str, str]) -> None:
    validar_archivos(archivos)
    raiz = directorio.resolve()
    for nombre, contenido in archivos.items():
        destino = (raiz / validar_nombre(nombre)).resolve()
        if not destino.is_relative_to(raiz):  # defensa extra frente a enlaces o rarezas
            raise ArchivoInvalido(f"nombre no permitido: {nombre!r}")
        destino.parent.mkdir(parents=True, exist_ok=True)
        destino.write_text(contenido, encoding="utf-8", newline="")


def construir_comando(latexmk: str, motor: str, principal: str, draft: bool = False) -> list[str]:
    """Construye el comando de compilación.

    Si draft=True, usa el motor TeX directamente (pdflatex/xelatex/lualatex) con -draftmode.
    Si draft=False, usa latexmk con el motor apropiado.
    """
    if motor not in MOTORES:
        raise ArchivoInvalido(f"motor desconocido: {motor!r}")
    if draft:
        # Pasada draft: motor TeX directo con -draftmode (evita bug MiKTeX latexmk)
        tex = shutil.which(TEX_ENGINES[motor])
        if tex is None:
            raise LatexmkNoDisponible(f"{TEX_ENGINES[motor]} no está en el PATH")
        return [
            tex,
            "-interaction=nonstopmode",
            "-file-line-error",
            "-synctex=1",
            "-no-shell-escape",
            "-draftmode",
            principal,
        ]
    # Pasada final: latexmk normal
    return [
        latexmk,
        "-norc",
        MOTORES[motor],
        "-interaction=nonstopmode",
        "-file-line-error",
        "-synctex=1",
        "-no-shell-escape",
        principal,
    ]


def _matar_arbol(proc: subprocess.Popen) -> None:
    """latexmk lanza a pdflatex como hijo: hay que matar todo el árbol, no solo a latexmk."""
    try:
        if os.name == "nt":
            subprocess.run(
                ["taskkill", "/T", "/F", "/PID", str(proc.pid)],
                capture_output=True,
                check=False,
                timeout=10,
            )
        else:
            os.killpg(proc.pid, signal.SIGKILL)
    except (OSError, subprocess.TimeoutExpired):
        proc.kill()


def _entorno_seguro() -> dict[str, str]:
    """Entorno de TeX que limita la lectura de archivos al directorio del proyecto.

    Evita que un documento use ``\\input{/ruta/absoluta}`` para volcar archivos de la
    máquina en el PDF. Cada distribución usa un ajuste distinto, así que se fijan ambos:

    - TeX Live: ``openin_any=p`` (kpathsea, modo paranoico).
    - MiKTeX: ``MIKTEX_ALLOWUNSAFEINPUTFILES=0`` (equivale a [Core]AllowUnsafeInputFiles).
    """
    return {**os.environ, "openin_any": "p", "MIKTEX_ALLOWUNSAFEINPUTFILES": "0"}


def _ejecutar(comando: list[str], cwd: Path, timeout: float) -> tuple[int | None, str, bool]:
    """Ejecuta el comando. Devuelve (returncode, salida, tiempo_agotado)."""
    opciones: dict = {}
    if os.name == "nt":
        opciones["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        opciones["start_new_session"] = True
    proc = subprocess.Popen(  # noqa: S603 - lista de argumentos, sin shell
        comando,
        cwd=cwd,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        env=_entorno_seguro(),
        **opciones,
    )
    try:
        salida, _ = proc.communicate(timeout=timeout)
        agotado = False
        codigo: int | None = proc.returncode
    except subprocess.TimeoutExpired:
        _matar_arbol(proc)
        salida, _ = proc.communicate()
        agotado = True
        codigo = None
    return codigo, salida.decode("utf-8", errors="replace"), agotado


_candado = threading.Lock()


def compilar(
    archivos: dict[str, str],
    principal: str,
    motor: str = "pdflatex",
    timeout: float = 60,
    project_id: str | None = None,
) -> Resultado:
    ruta_principal = validar_nombre(principal)
    if ruta_principal.suffix.lower() != ".tex":
        raise ArchivoInvalido("el archivo principal debe ser .tex")
    if principal not in archivos:
        raise ArchivoInvalido("el archivo principal no está entre los archivos enviados")
    validar_archivos(archivos)  # antes de buscar latexmk: entrada inválida -> 422, no 503
    latexmk = shutil.which("latexmk")
    if latexmk is None:
        raise LatexmkNoDisponible("latexmk no está en el PATH")
    if not _candado.acquire(blocking=False):
        raise AgenteOcupado("ya hay una compilación en curso")
    try:
        # Fix 2: directorio persistente por proyecto+motor (reusa .aux, .toc, etc.)
        if project_id:
            directorio = _cache_dir(project_id, motor)
            directorio.mkdir(parents=True, exist_ok=True)
            # Limpiar archivos .pdf/.synctex.gz previos para evitar basura
            for ext in (".pdf", ".synctex.gz"):
                for f in directorio.glob(f"*{ext}"):
                    try:
                        f.unlink()
                    except OSError:
                        pass
        else:
            # Fallback a directorio temporal si no hay project_id
            with tempfile.TemporaryDirectory(prefix="latex-collab-") as tmp:
                directorio = Path(tmp)
                return _compilar_en_directorio(
                    latexmk, motor, str(ruta_principal), archivos, timeout, directorio
                )
        return _compilar_en_directorio(
            latexmk, motor, str(ruta_principal), archivos, timeout, directorio
        )
    finally:
        _candado.release()


def _compilar_en_directorio(
    latexmk: str,
    motor: str,
    principal: str,
    archivos: dict[str, str],
    timeout: float,
    directorio: Path,
) -> Resultado:
    """Ejecuta compilación en directorio dado (persistente o temporal)."""
    inicio = time.monotonic()
    escribir_archivos(directorio, archivos)

    # Fix 1: dos pasadas - draftmode (sin PDF) + final (con PDF)
    cmd_draft = construir_comando(latexmk, motor, principal, draft=True)
    cmd_final = construir_comando(latexmk, motor, principal, draft=False)

    # Pasada 1: draftmode (rápida, genera .aux/.toc)
    # No fallar si returncode != 0 (xelatex devuelve 1 con -draftmode aunque genere .aux)
    # Solo fallar en timeout; comprobar que se generó .aux como señal de progreso.
    codigo, salida, agotado = _ejecutar(cmd_draft, directorio, timeout / 2)
    if agotado:
        ms = int((time.monotonic() - inicio) * 1000)
        base = directorio / Path(principal).with_suffix("")
        log = base.with_suffix(".log")
        log_bytes = log.read_bytes()[:MAX_LOG] if log.exists() else b""
        log_texto = log_bytes.decode("utf-8", errors="replace")
        problemas = parsear_log(log_texto)
        return Resultado(
            ok=False, returncode=codigo, pdf=None, log=log_texto, salida=salida[-MAX_SALIDA:],
            tiempo_ms=ms, tiempo_agotado=True, problemas=problemas,
        )
    # Verificar que la pasada draft generó algo útil (.aux)
    base = directorio / Path(principal).with_suffix("")
    if not base.with_suffix(".aux").exists():
        # Draft falló sin generar auxiliares: tratar como error real
        ms = int((time.monotonic() - inicio) * 1000)
        log = base.with_suffix(".log")
        log_bytes = log.read_bytes()[:MAX_LOG] if log.exists() else b""
        log_texto = log_bytes.decode("utf-8", errors="replace")
        problemas = parsear_log(log_texto)
        return Resultado(
            ok=False, returncode=codigo, pdf=None, log=log_texto, salida=salida[-MAX_SALIDA:],
            tiempo_ms=ms, tiempo_agotado=False, problemas=problemas,
        )

    # Pasada 2: final (genera PDF)
    codigo, salida, agotado = _ejecutar(cmd_final, directorio, timeout / 2)
    ms = int((time.monotonic() - inicio) * 1000)

    pdf = base.with_suffix(".pdf")
    log = base.with_suffix(".log")
    log_bytes = log.read_bytes()[:MAX_LOG] if log.exists() else b""
    log_texto = log_bytes.decode("utf-8", errors="replace")
    problemas = parsear_log(log_texto)

    return Resultado(
        ok=codigo == 0 and pdf.exists(),
        returncode=codigo,
        pdf=pdf.read_bytes() if pdf.exists() else None,
        log=log_texto,
        salida=salida[-MAX_SALIDA:],
        tiempo_ms=ms,
        tiempo_agotado=agotado,
        problemas=problemas,
    )