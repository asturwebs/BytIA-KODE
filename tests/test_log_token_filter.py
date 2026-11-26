"""El token del bot de Telegram no puede llegar al log de B-KODE.

La API de Telegram lleva el token en la URL (``/bot<token>/<método>``) y ``httpx``
registra cada petición con la URL completa. Con el log raíz en INFO, el token
entero acababa en ``~/.bytia-kode/logs/bytia-kode.log`` en cada sondeo
(21.473 líneas medidas el 26-nov-26).
"""

from __future__ import annotations

import logging
import re

import pytest

import bytia_kode

TOKEN = "123456789:" + "AZaz09_-" * 4 + "AZ-"  # 35 caracteres tras los dos puntos, como un token real; acabado en «-»
URL = f"https://api.telegram.org/bot{TOKEN}/getUpdates"


def _record(mensaje, args=None, exc_info=None):
    return logging.LogRecord("prueba", logging.INFO, __file__, 1, mensaje, args, exc_info)


class TestFiltroDeToken:
    """La red de seguridad: lo que pasa por el manejador del log sale sin el token."""

    def test_la_url_de_telegram_queda_sin_token(self):
        record = _record('HTTP Request: GET %s "HTTP/1.1 200 OK"', (URL,))

        assert bytia_kode._RedactBotTokenFilter().filter(record) is True

        texto = record.getMessage()
        assert TOKEN not in texto
        assert 'GET https://api.telegram.org/bot<redacted>/getUpdates "HTTP/1.1 200 OK"' in texto

    def test_un_record_sin_token_no_se_toca(self):
        record = _record("Tool call: %s(%s)", ("bash", "ls -la"))

        bytia_kode._RedactBotTokenFilter().filter(record)

        assert record.getMessage() == "Tool call: bash(ls -la)"
        assert record.msg == "Tool call: %s(%s)"

    def test_el_token_de_una_traza_tambien_se_tapa(self):
        # httpx.HTTPStatusError lleva la URL en su mensaje: entra al log dentro de la traza,
        # que el formateador compone aparte del mensaje.
        try:
            raise RuntimeError(f"Client error '401 Unauthorized' for url '{URL}'")
        except RuntimeError as error:
            traza = (type(error), error, error.__traceback__)
        record = _record("getUpdates falló", None, traza)

        bytia_kode._RedactBotTokenFilter().filter(record)
        texto = logging.Formatter("%(message)s").format(record)

        assert TOKEN not in texto
        assert "RuntimeError: Client error '401 Unauthorized' for url 'https://api.telegram.org/bot<redacted>/getUpdates'" in texto

    def test_un_record_hecho_a_mano_con_exc_info_verdadero(self):
        # ``Logger._log`` convierte ese True en la excepción en curso; un LogRecord hecho a mano lo guarda tal cual.
        try:
            raise RuntimeError(f"for url '{URL}'")
        except RuntimeError:
            record = _record("fallo", None, True)
            bytia_kode._RedactBotTokenFilter().filter(record)

        texto = logging.Formatter("%(message)s").format(record)
        assert TOKEN not in texto
        assert "RuntimeError: for url 'https://api.telegram.org/bot<redacted>/getUpdates'" in texto

    @pytest.mark.parametrize("antes, despues", [
        ("Bot(token='%s')", "Bot(token='<redacted>')"),
        ("telegram_token=%s", "telegram_token=<redacted>"),
        ('{"token": "%s"}', '{"token": "<redacted>"}'),
        ("%s", "<redacted>"),
    ])
    def test_el_token_suelto_tambien_se_tapa(self, antes, despues):
        # Hoy ninguna línea lo escribe fuera de una URL; el filtro no depende de que siga siendo así.
        record = _record(antes % TOKEN)

        bytia_kode._RedactBotTokenFilter().filter(record)

        assert record.getMessage() == despues

    @pytest.mark.parametrize("texto", [
        "sha256:" + "a" * 64,
        "created 1790337732044:ok",
        "medido a las 00:12:34 con 40 caracteres exactos",
        "chat con bot12:corto",
    ])
    def test_lo_que_solo_se_parece_no_se_toca(self, texto):
        record = _record(texto)

        bytia_kode._RedactBotTokenFilter().filter(record)

        assert record.getMessage() == texto

    def test_dos_tokens_en_un_mensaje(self):
        otro = "987654321:" + "b" * 35
        record = _record("reintentos: %s y %s", (URL, f"/bot{otro}/sendMessage"))

        bytia_kode._RedactBotTokenFilter().filter(record)

        assert TOKEN not in record.getMessage()
        assert otro not in record.getMessage()
        assert record.getMessage().count("<redacted>") == 2

    def test_lo_que_no_tiene_forma_de_token_se_deja(self):
        record = _record("chat con bot12:corto sobre bots y robot")

        bytia_kode._RedactBotTokenFilter().filter(record)

        assert record.getMessage() == "chat con bot12:corto sobre bots y robot"

    def test_un_record_sin_args_ni_numero_de_linea_no_rompe(self):
        record = logging.LogRecord("prueba", logging.ERROR, "?", 0, "fallo en " + URL, None, None)

        bytia_kode._RedactBotTokenFilter().filter(record)

        assert TOKEN not in record.getMessage()

    def test_una_traza_ya_formateada_por_otro_manejador_tambien_se_tapa(self):
        # Si otro manejador pasó antes, el formateador reutiliza ese texto tal cual.
        try:
            raise RuntimeError(f"for url '{URL}'")
        except RuntimeError as error:
            traza = (type(error), error, error.__traceback__)
        record = _record("fallo", None, traza)
        record.exc_text = logging.Formatter().formatException(record.exc_info)
        assert TOKEN in record.exc_text  # presupuesto del test

        bytia_kode._RedactBotTokenFilter().filter(record)

        assert TOKEN not in record.exc_text
        assert "bot<redacted>" in record.exc_text

    def test_un_record_mal_formado_no_tira_a_quien_llama_al_log(self):
        # Sin filtro, un registro así pierde su línea dentro de ``emit`` y sigue el proceso.
        # El filtro corre fuera de ese ``try``: no puede lanzar.
        record = _record("faltan argumentos: %s %s", ("uno",))
        with pytest.raises(TypeError):
            record.getMessage()

        assert bytia_kode._RedactBotTokenFilter().filter(record) is True

        assert "descartado" in record.getMessage()
        assert record.exc_info is None and record.exc_text is None


class TestManejadorDelLog:
    """Todo el log de B-KODE pasa por un único manejador de fichero: ahí va el filtro."""

    def test_el_fichero_no_contiene_el_token(self, tmp_path):
        destino = tmp_path / "bytia-kode.log"
        manejador = bytia_kode._build_log_handler(str(destino))
        try:
            manejador.handle(_record("INFO con token: %s", (URL,)))
            manejador.handle(logging.LogRecord(
                "httpx", logging.ERROR, "?", 0, "petición fallida", None,
                (RuntimeError, RuntimeError(f"for url '{URL}'"), None),
            ))
        finally:
            manejador.close()

        texto = destino.read_text(encoding="utf-8")
        assert TOKEN not in texto
        assert "INFO con token: https://api.telegram.org/bot<redacted>/getUpdates" in texto
        assert "RuntimeError: for url 'https://api.telegram.org/bot<redacted>/getUpdates'" in texto

    def test_rotacion_y_formato_como_antes(self, tmp_path):
        manejador = bytia_kode._build_log_handler(str(tmp_path / "bytia-kode.log"))
        try:
            assert manejador.maxBytes == 1_000_000
            assert manejador.backupCount == 3
            assert manejador.encoding == "utf-8"
            linea = manejador.format(_record("hola %s", ("mundo",)))
        finally:
            manejador.close()

        assert re.fullmatch(r"\d{2}:\d{2}:\d{2} INFO    \[prueba\] hola mundo", linea)


class TestPeticionesDeRed:
    """El ruido de origen: httpx ya no registra cada petición; sus avisos y errores sí."""

    def test_httpx_y_httpcore_pasan_a_warning(self):
        # ``setLevel`` y no tocar el atributo: Logger.cachea los niveles calculados y solo setLevel lo limpia.
        niveles = {nombre: logging.getLogger(nombre).level for nombre in ("httpx", "httpcore")}
        try:
            for nombre in niveles:
                logging.getLogger(nombre).setLevel(logging.DEBUG)

            bytia_kode._silence_request_logs()

            for nombre in niveles:
                assert logging.getLogger(nombre).isEnabledFor(logging.INFO) is False
                assert logging.getLogger(nombre).isEnabledFor(logging.WARNING) is True
        finally:
            for nombre, nivel in niveles.items():
                logging.getLogger(nombre).setLevel(nivel)

    def test_setup_logging_deja_el_log_raiz_montado(self, tmp_path, monkeypatch):
        raiz = logging.getLogger()
        apartados = list(raiz.handlers)  # pytest captura por aquí: se apartan y se devuelven
        nivel_raiz = raiz.level
        niveles = {n: logging.getLogger(n).level for n in ("httpx", "httpcore")}
        for manejador in apartados:
            raiz.removeHandler(manejador)
        monkeypatch.setenv("HOME", str(tmp_path))
        try:
            bytia_kode._setup_logging()

            assert len(raiz.handlers) == 1
            assert any(isinstance(f, bytia_kode._RedactBotTokenFilter) for f in raiz.handlers[0].filters)
            logging.getLogger("httpx").info("HTTP Request: GET %s", URL)  # por debajo del nivel: no se guarda
            logging.getLogger("httpx").warning("reintentando %s", URL)
            texto = (tmp_path / ".bytia-kode" / "logs" / "bytia-kode.log").read_text(encoding="utf-8")
        finally:
            for manejador in list(raiz.handlers):
                raiz.removeHandler(manejador)
                manejador.close()
            for manejador in apartados:
                raiz.addHandler(manejador)
            raiz.setLevel(nivel_raiz)
            for nombre, nivel in niveles.items():
                logging.getLogger(nombre).setLevel(nivel)

        assert TOKEN not in texto
        assert "reintentando https://api.telegram.org/bot<redacted>/getUpdates" in texto
        assert "HTTP Request" not in texto

    def test_con_el_log_raiz_ya_montado_la_proteccion_va_a_ese_log(self, tmp_path):
        # Si otro montó el log raíz antes de que se cargara el paquete, no hay fichero propio:
        # la protección no puede depender de que el paquete sea el primero en tocar el log.
        raiz = logging.getLogger()
        nivel_raiz = raiz.level
        niveles = {n: logging.getLogger(n).level for n in ("httpx", "httpcore")}
        ajeno = logging.FileHandler(str(tmp_path / "ajeno.log"), encoding="utf-8")
        raiz.addHandler(ajeno)
        try:
            cuantos = len(raiz.handlers)
            for nombre in niveles:
                logging.getLogger(nombre).setLevel(logging.DEBUG)

            bytia_kode._setup_logging()
            bytia_kode._setup_logging()  # el paquete se carga dos veces: el filtro no se duplica

            assert len(raiz.handlers) == cuantos
            assert sum(isinstance(f, bytia_kode._RedactBotTokenFilter) for f in ajeno.filters) == 1
            logging.getLogger("httpx").info("HTTP Request: GET %s", URL)
            logging.getLogger("httpx").warning("reintentando %s", URL)
            texto = (tmp_path / "ajeno.log").read_text(encoding="utf-8")
        finally:
            raiz.removeHandler(ajeno)
            ajeno.close()
            raiz.setLevel(nivel_raiz)
            for nombre, nivel in niveles.items():
                logging.getLogger(nombre).setLevel(nivel)

        assert TOKEN not in texto
        assert "reintentando https://api.telegram.org/bot<redacted>/getUpdates" in texto
        assert "HTTP Request" not in texto
