"""Parser de log de LaTeX (fase 6).

Extrae errores y advertencias con archivo, línea, mensaje y tipo.
Compatible con pdflatex, xelatex, lualatex usando -file-line-error.
"""
import re
from dataclasses import dataclass
from enum import StrEnum


class TipoProblema(StrEnum):
    ERROR = "error"
    WARNING = "warning"


@dataclass(frozen=True)
class Problema:
    archivo: str
    linea: int
    mensaje: str
    tipo: TipoProblema

    def a_dict(self) -> dict:
        return {
            "archivo": self.archivo,
            "linea": self.linea,
            "mensaje": self.mensaje,
            "tipo": self.tipo.value,
        }


_RE_FILE_LINE_ERROR = re.compile(
    r"^(?P<archivo>[^:]+):(?P<linea>\d+):\s*(?P<mensaje>.+)$"
)

_RE_L_DOT = re.compile(r"^l\.(?P<linea>\d+)\s*(?P<resto>.*)$")

_RE_ERROR_START = re.compile(
    r"^!\s*(?P<mensaje>.+)$"
)

_RE_WARNING = re.compile(
    r"^(LaTeX|Package\s+\S+|Class)\s+Warning\s*:?\s*(?P<mensaje>.+)$"
)

_RE_FATAL = re.compile(
    r"^!\s*(Fatal|Emergency stop)\.?\s*(?P<mensaje>.*)$", re.IGNORECASE
)


def parsear_log(log: str) -> list[Problema]:
    """Parsea el log de LaTeX y devuelve lista de Problema (errores + warnings)."""
    problemas: list[Problema] = []
    lineas = log.splitlines()
    i = 0
    archivo_actual = "main.tex"  # fallback

    while i < len(lineas):
        linea = lineas[i]

        # 1. Formato file:line:msg (gracias a -file-line-error)
        m = _RE_FILE_LINE_ERROR.match(linea)
        if m:
            archivo_actual = m.group("archivo")
            problemas.append(
                Problema(
                    archivo=archivo_actual,
                    linea=int(m.group("linea")),
                    mensaje=m.group("mensaje").strip(),
                    tipo=TipoProblema.ERROR,
                )
            )
            i += 1
            continue

        # 2. Fatal / Emergency stop (antes que error genérico para prioridad)
        m = _RE_FATAL.match(linea)
        if m:
            tipo_fatal = m.group(1)  # "Fatal" o "Emergency stop"
            msg_extra = (m.group("mensaje") or "").strip()
            msg = f"{tipo_fatal}: {msg_extra}" if msg_extra else tipo_fatal
            problemas.append(
                Problema(
                    archivo=archivo_actual,
                    linea=1,
                    mensaje=msg,
                    tipo=TipoProblema.ERROR,
                )
            )
            i += 1
            continue

        # 3. Error clásico: "! ..." seguido de "l.<num> ..."
        m = _RE_ERROR_START.match(linea)
        if m:
            msg = m.group("mensaje").strip()
            # Buscar la línea "l.X" en las siguientes líneas
            linea_num = None
            for j in range(i + 1, min(i + 5, len(lineas))):
                m_l = _RE_L_DOT.match(lineas[j].strip())
                if m_l:
                    linea_num = int(m_l.group("linea"))
                    break
            if linea_num is not None:
                problemas.append(
                    Problema(
                        archivo=archivo_actual,
                        linea=linea_num,
                        mensaje=msg,
                        tipo=TipoProblema.ERROR,
                    )
                )
            i += 1
            continue

        # 4. Warning: "LaTeX Warning: ...", "Package X Warning: ...", etc.
        m = _RE_WARNING.match(linea)
        if m:
            # Los warnings a veces tienen "on input line X"
            prefix = m.group(1).strip()  # "LaTeX", "Package hyperref", "Class"
            msg = m.group("mensaje").strip()
            linea_num = None
            if "on input line" in msg:
                try:
                    linea_str = msg.split("on input line")[-1].strip().split()[0]
                    linea_num = int(linea_str.rstrip("."))
                    msg = msg.split("on input line")[0].strip().rstrip(".")
                except (ValueError, IndexError):
                    pass
            # Si no hay línea en el warning, buscar "l.X" en líneas siguientes
            if linea_num is None:
                for j in range(i + 1, min(i + 3, len(lineas))):
                    m_l = _RE_L_DOT.match(lineas[j].strip())
                    if m_l:
                        linea_num = int(m_l.group("linea"))
                        break
            if linea_num is None:
                linea_num = 1  # fallback
            problemas.append(
                Problema(
                    archivo=archivo_actual,
                    linea=linea_num,
                    mensaje=f"{prefix}: {msg}",
                    tipo=TipoProblema.WARNING,
                )
            )
            i += 1
            continue

        # Detectar cambio de archivo en el log (ej. "(./cap1.tex")
        m_archivo = re.match(r"^\(([^)]+\.tex)", linea)
        if m_archivo:
            archivo_actual = m_archivo.group(1)

        i += 1

    return problemas