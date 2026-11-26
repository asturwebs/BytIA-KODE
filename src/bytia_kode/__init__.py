"""BytIA KODE - Agentic coding CLI & Telegram bot"""
from __future__ import annotations

import logging
import re
import sys
from importlib.metadata import PackageNotFoundError, version
from logging.handlers import RotatingFileHandler
from pathlib import Path


def _read_pyproject_version() -> str:
    """Versión desde el ``pyproject.toml`` del checkout, o ``"unknown"``.

    Último recurso: sólo entra cuando ``importlib.metadata`` no encuentra la
    distribución (fuente sin instalar). Nunca devuelve un número inventado —
    el antiguo ``"0.3.0"`` era un valor muerto que acababa impreso en el
    header del TUI y en el menú del bot, mintiendo sobre la versión real
    (hallazgo del anexo de auditoría ``reports/DEVOPS-devops-annex-de57bd59.md``).
    """
    try:
        pyproject = Path(__file__).resolve().parents[2] / "pyproject.toml"
        for line in pyproject.read_text(encoding="utf-8").splitlines():
            if line.startswith("version = "):
                return line.split("=", 1)[1].strip().strip('"')
    except Exception:
        pass
    return "unknown"


try:
    __version__ = version("bytia-kode")
except PackageNotFoundError:
    __version__ = _read_pyproject_version()

# Hoja: sólo stdlib, no importa nada del paquete (ver _build_info docstring).
from bytia_kode._build_info import version_suffix


def version_label() -> str:
    """Versión + commit del build: ``0.8.0+60bac33`` o ``0.8.0`` a secas."""
    return f"{__version__}{version_suffix()}"


# La API de Telegram lleva el token del bot en la URL (``/bot<token>/<método>``). Se tapa también
# el token suelto (``<id>:<secreto>`` sin el prefijo), por si algún día se registra fuera de una URL.
# Sin límite de palabra al final: el secreto puede acabar en ``-`` o ``_``, y ahí no hay límite de palabra.
_TOKEN_DE_BOT = re.compile(r"bot(\d+:[A-Za-z0-9_-]{20,})|\b\d{6,12}:[A-Za-z0-9_-]{30,}")
# Librerías que registran cada petición con la URL completa: a INFO era una línea por sondeo del bot.
_LOGS_DE_PETICIONES = ("httpx", "httpcore")


def _tapar_token_de_bot(texto: str) -> str:
    """Sustituye ``bot<id>:<secreto>`` por ``bot<redacted>`` y el token suelto por ``<redacted>``."""
    return _TOKEN_DE_BOT.sub(lambda m: "bot<redacted>" if m.group(1) else "<redacted>", texto)


def _traza_de(exc_info: object) -> tuple:
    """``exc_info`` en forma de tupla, como lo normaliza ``Logger._log``.

    Un ``LogRecord`` construido a mano puede traer ``True`` o la propia excepción.
    """
    if isinstance(exc_info, BaseException):
        return (type(exc_info), exc_info, exc_info.__traceback__)
    if not isinstance(exc_info, tuple):
        return sys.exc_info()
    return exc_info


class _RedactBotTokenFilter(logging.Filter):
    """Red de seguridad del log: ningún record llega al fichero con el token del bot.

    Cubre el mensaje y la traza, que el formateador compone aparte:
    ``httpx.HTTPStatusError`` lleva la URL completa en su mensaje.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            mensaje = record.getMessage()
            tapado = _tapar_token_de_bot(mensaje)
            if tapado != mensaje:
                record.msg, record.args = tapado, None
            if record.exc_info:
                if not record.exc_text:
                    record.exc_text = logging.Formatter().formatException(_traza_de(record.exc_info))
                record.exc_text = _tapar_token_de_bot(record.exc_text)
        except Exception:
            # Un filtro corre fuera del ``try`` de ``emit``: si lanza, tira a quien llamó al log.
            # Ante un registro que no se puede tapar con garantías, se descarta su contenido.
            record.msg = "<log: registro descartado al no poder tapar el token>"
            record.args = None
            record.exc_info = record.exc_text = None
        return True


def _silence_request_logs() -> None:
    """``httpx`` deja de registrar cada petición; sus avisos y errores siguen entrando (tapados)."""
    for nombre in _LOGS_DE_PETICIONES:
        logging.getLogger(nombre).setLevel(logging.WARNING)


def _build_log_handler(target: str) -> RotatingFileHandler:
    """El único destino del log de B-KODE: todo lo que pasa por aquí sale sin el token del bot."""
    handler = RotatingFileHandler(target, maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    handler.setFormatter(logging.Formatter(
        "%(asctime)s %(levelname)-7s [%(name)s] %(message)s", datefmt="%H:%M:%S",
    ))
    handler.addFilter(_RedactBotTokenFilter())
    return handler


def _setup_logging() -> None:
    _silence_request_logs()
    raiz = logging.getLogger()
    if raiz.handlers:
        # El log raíz ya lo montó otro: no se crea el fichero propio, pero nada llega con el token.
        for manejador in raiz.handlers:
            if not any(isinstance(filtro, _RedactBotTokenFilter) for filtro in manejador.filters):
                manejador.addFilter(_RedactBotTokenFilter())
        return
    log_dir = Path.home() / ".bytia-kode" / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(level=logging.INFO, handlers=[_build_log_handler(str(log_dir / "bytia-kode.log"))])


_setup_logging()

from bytia_kode import context
from bytia_kode import session
from bytia_kode import agent
from bytia_kode import config
from bytia_kode import tools

__all__ = ["context", "session", "agent", "config", "tools"]
