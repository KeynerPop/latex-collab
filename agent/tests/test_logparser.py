"""Tests para el parser de log de LaTeX (fase 6)."""
from agent.logparser import Problema, TipoProblema, parsear_log


def test_parsear_error_file_line_error():
    """Error con formato file:line:msg (gracias a -file-line-error)."""
    log = "main.tex:10: Undefined control sequence \\foo\n"
    problemas = parsear_log(log)
    assert len(problemas) == 1
    assert problemas[0].archivo == "main.tex"
    assert problemas[0].linea == 10
    assert "Undefined control sequence" in problemas[0].mensaje
    assert problemas[0].tipo == TipoProblema.ERROR


def test_parsear_error_clasico_con_l_punto():
    """Error clásico: '! ...' seguido de 'l.123 ...'."""
    log = (
        "! Undefined control sequence.\n"
        "l.5 \\comandoquenoexiste\n"
    )
    problemas = parsear_log(log)
    assert len(problemas) == 1
    assert problemas[0].linea == 5
    assert "Undefined control sequence" in problemas[0].mensaje
    assert problemas[0].tipo == TipoProblema.ERROR


def test_parsear_warning_con_on_input_line():
    """Warning con 'on input line X'."""
    log = (
        "LaTeX Warning: Citation 'ref' on input line 3.\n"
    )
    problemas = parsear_log(log)
    assert len(problemas) == 1
    assert problemas[0].linea == 3
    assert "Citation 'ref'" in problemas[0].mensaje
    assert problemas[0].tipo == TipoProblema.WARNING


def test_parsear_warning_package():
    """Warning de paquete."""
    log = (
        "Package hyperref Warning: Option `pdftex' not allowed.\n"
    )
    problemas = parsear_log(log)
    assert len(problemas) == 1
    assert problemas[0].tipo == TipoProblema.WARNING
    assert "hyperref" in problemas[0].mensaje


def test_parsear_multiples_archivos():
    """Detecta cambio de archivo en el log (parentesis)."""
    log = (
        "(./cap1.tex\n"
        "cap1.tex:5: Error en cap1\n"
        "(./cap2.tex\n"
        "cap2.tex:10: Error en cap2\n"
    )
    problemas = parsear_log(log)
    assert len(problemas) == 2
    assert problemas[0].archivo == "cap1.tex"
    assert problemas[0].linea == 5
    assert problemas[1].archivo == "cap2.tex"
    assert problemas[1].linea == 10


def test_parsear_error_fatal():
    """Error fatal / emergency stop."""
    log = "! Emergency stop.\n"
    problemas = parsear_log(log)
    assert len(problemas) == 1
    assert problemas[0].tipo == TipoProblema.ERROR
    assert "Emergency stop" in problemas[0].mensaje


def test_parsear_warning_sin_linea_usa_l_punto():
    """Warning sin 'on input line' usa 'l.X' de la línea siguiente."""
    log = (
        "LaTeX Warning: Float too large for page.\n"
        "l.7\n"
    )
    problemas = parsear_log(log)
    assert len(problemas) == 1
    assert problemas[0].linea == 7
    assert problemas[0].tipo == TipoProblema.WARNING


def test_parsear_log_vacio():
    """Log vacío no da problemas."""
    assert parsear_log("") == []


def test_parsear_solo_salida_normal():
    """Salida normal de compilación exitosa no da problemas."""
    log = (
        "This is pdfTeX, Version 3.141592653-2.6-1.40.26 (TeX Live 2024)\n"
        "Output written on main.pdf (1 page, 12345 bytes).\n"
        "Transcript written on main.log.\n"
    )
    assert parsear_log(log) == []


def test_parsear_error_con_archivo_subdirectorio():
    """Error en archivo en subdirectorio."""
    log = "capitulos/intro.tex:3: Missing $ inserted\n"
    problemas = parsear_log(log)
    assert len(problemas) == 1
    assert problemas[0].archivo == "capitulos/intro.tex"
    assert problemas[0].linea == 3


def test_parsear_multiples_errores():
    """Varios errores en el mismo log."""
    log = (
        "main.tex:5: Undefined control sequence\n"
        "main.tex:10: Missing $ inserted\n"
        "refs.bib:1: BibTeX error\n"
    )
    problemas = parsear_log(log)
    assert len(problemas) == 3
    assert [p.linea for p in problemas] == [5, 10, 1]
    assert [p.archivo for p in problemas] == ["main.tex", "main.tex", "refs.bib"]


def test_problema_a_dict():
    """Serialización a dict para API."""
    p = Problema(archivo="main.tex", linea=5, mensaje="Error", tipo=TipoProblema.ERROR)
    d = p.a_dict()
    assert d == {"archivo": "main.tex", "linea": 5, "mensaje": "Error", "tipo": "error"}