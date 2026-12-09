import shutil
import sys
import time

import pytest

from agent import compile as comp
from agent.compile import ArchivoInvalido, construir_comando, validar_nombre

MINIMO = "\\documentclass{article}\n\\begin{document}\nHola.\n\\end{document}\n"


@pytest.mark.parametrize(
    "nombre", ["main.tex", "cap/intro.tex", "refs.bib", "a b.tex", "UPPER.TEX", "punto..tex"]
)
def test_nombres_validos(nombre):
    validar_nombre(nombre)


@pytest.mark.parametrize(
    "nombre",
    [
        "",
        "../fuera.tex",
        "a/../../fuera.tex",
        "/etc/passwd.tex",
        "C:/x.tex",
        "a\\b.tex",
        "x\x00.tex",
        ".oculto.tex",
        "latexmkrc",
        ".latexmkrc",
        "sub/latexmkrc",
        "programa.exe",
        "script.sh",
        "sinextension",
        "NUL.tex",
        "con.txt",
        "carpeta./a.tex",
        "x/" * 100 + "a.tex",
    ],
)
def test_nombres_peligrosos(nombre):
    with pytest.raises(ArchivoInvalido):
        validar_nombre(nombre)


def test_comando_es_seguro():
    cmd = construir_comando("latexmk", "xelatex", "main.tex")
    assert isinstance(cmd, list)  # sin shell
    assert cmd[1] == "-norc"
    assert "-no-shell-escape" in cmd
    assert "-shell-escape" not in cmd
    assert "-xelatex" in cmd
    assert cmd[-1] == "main.tex"


def test_motor_desconocido():
    with pytest.raises(ArchivoInvalido):
        construir_comando("latexmk", "bash", "main.tex")


def test_limites():
    with pytest.raises(ArchivoInvalido):
        comp.compilar({"main.tex": MINIMO, **{f"a{i}.tex": "" for i in range(300)}}, "main.tex")
    with pytest.raises(ArchivoInvalido):
        comp.compilar({"main.tex": "x" * (6 * 1024 * 1024)}, "main.tex")


def test_principal_debe_existir_y_ser_tex():
    with pytest.raises(ArchivoInvalido):
        comp.compilar({"otro.tex": MINIMO}, "main.tex")
    with pytest.raises(ArchivoInvalido):
        comp.compilar({"refs.bib": ""}, "refs.bib")


def test_timeout_mata_el_proceso(monkeypatch):
    """Un proceso colgado (y su hijo) debe morir al agotarse el tiempo."""
    codigo = (
        "import subprocess, sys, time;"
        "subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)']);"
        "time.sleep(60)"
    )
    monkeypatch.setattr(comp.shutil, "which", lambda _: "latexmk")
    # Se llama 2 veces (draft + final), ambas deben timeout
    monkeypatch.setattr(comp, "construir_comando", lambda *a, **kw: [sys.executable, "-c", codigo])
    inicio = time.monotonic()
    r = comp.compilar({"main.tex": MINIMO}, "main.tex", timeout=1)
    assert time.monotonic() - inicio < 15
    assert r.tiempo_agotado and not r.ok and r.pdf is None


def test_agente_ocupado(monkeypatch):
    monkeypatch.setattr(comp.shutil, "which", lambda _: "latexmk")
    assert comp._candado.acquire(blocking=False)
    try:
        with pytest.raises(comp.AgenteOcupado):
            comp.compilar({"main.tex": MINIMO}, "main.tex")
    finally:
        comp._candado.release()


def test_sin_latexmk(monkeypatch):
    monkeypatch.setattr(comp.shutil, "which", lambda _: None)
    with pytest.raises(comp.LatexmkNoDisponible):
        comp.compilar({"main.tex": MINIMO}, "main.tex")


needs_tex = pytest.mark.skipif(shutil.which("latexmk") is None, reason="latexmk no instalado")


@needs_tex
def test_compilacion_real():
    r = comp.compilar({"main.tex": MINIMO}, "main.tex", timeout=120)
    assert r.ok, r.salida
    assert r.pdf is not None and r.pdf.startswith(b"%PDF")
    assert "Output written" in r.log


@needs_tex
def test_compilacion_con_error_devuelve_log():
    mal = "\\documentclass{article}\n\\begin{document}\n\\comandoquenoexiste\n\\end{document}\n"
    r = comp.compilar({"main.tex": mal}, "main.tex", timeout=120)
    assert not r.ok
    assert "Undefined control sequence" in r.log
    assert "main.tex:3" in r.log  # -file-line-error


@needs_tex
def test_shell_escape_desactivado():
    """\\write18 no debe ejecutar nada aunque el documento lo intente."""
    doc = (
        "\\documentclass{article}\n\\begin{document}\nTexto.\n"
        "\\immediate\\write18{echo hola > pwned.txt}\n\\end{document}\n"
    )
    r = comp.compilar({"main.tex": doc}, "main.tex", timeout=120)
    assert r.ok, r.salida
    lineas = [ln for ln in r.log.splitlines() if "runsystem" in ln]
    assert all("executed" not in ln for ln in lineas)

@needs_tex
def test_no_lee_archivos_fuera_del_proyecto(tmp_path):
    secreto = tmp_path / "secreto.txt"
    secreto.write_text("SECRETO-LOCAL\n")
    ruta = secreto.as_posix()
    fuente = f"\\documentclass{{article}}\\begin{{document}}\\input{{{ruta}}}\\end{{document}}\n"
    r = comp.compilar({"main.tex": fuente}, "main.tex")
    assert not r.ok  # el archivo absoluto no se puede abrir