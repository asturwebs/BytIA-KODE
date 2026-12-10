import sys
from pathlib import Path

import pytest

# El hook de build (hatch_build.py) vive en la raíz del repo, no en el paquete
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


@pytest.fixture(autouse=True)
def _jeval_hermetic(monkeypatch, tmp_path):
    """Ningún test escribe en el log real del guardarraíl ni llama a Jev.

    config.py carga ~/.bytia-kode/.env al importarse, así que el JEVAL_MODE
    del desarrollador (shadow/enforce) entraba en la suite: los tests
    ensuciaban ~/.local/state/jev-router/kode-guardrail.jsonl con sus
    comandos de prueba y, en enforce, un test que ejecute herramientas podía
    consultar la API real con la clave real. Cada test arranca en off y con
    el log en tmp_path; los que prueban el guardarraíl fijan su propio modo.
    """
    from bytia_kode import guardrail

    monkeypatch.setattr(guardrail, "STATE_DIR", tmp_path / "jev-router")
    monkeypatch.setattr(guardrail, "_gate", None)
    monkeypatch.setenv("JEVAL_MODE", "off")
    monkeypatch.delenv("JEVAL_ON_ERROR", raising=False)


@pytest.fixture(autouse=True)
def _allowlist_hermetic(monkeypatch):
    """La allowlist viva de la tool bash se construye al importar registry
    con el EXTRA_BINARIES del ~/.bytia-kode/.env del desarrollador: en local
    la suite corría con binarios que la CI no tiene. Cada test arranca con
    la allowlist por defecto; los que necesitan otra la amplían ellos."""
    from bytia_kode.tools import registry

    monkeypatch.setattr(registry, "_ALLOWED_BINARIES", set(registry._DEFAULT_BINARIES))
