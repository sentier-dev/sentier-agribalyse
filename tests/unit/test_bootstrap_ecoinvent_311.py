"""Unit tests for ``scripts/bootstrap_ecoinvent_311.py``.

The script must be importable without side effects and must run the
ecoinvent import single-process. bw2io defaults to ``use_mp=True``; with
the ``spawn`` start method (Windows, macOS) every worker re-imports the
main module, so module-level work re-runs the import recursively. Reported
by ADEME on 2026-09-30.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType
from unittest.mock import MagicMock

import pytest

_SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "bootstrap_ecoinvent_311.py"


def _load(monkeypatch, databases):
    bd = ModuleType("bw2data")
    bd.projects = MagicMock()
    bd.projects.dir = "/tmp/project"
    bd.databases = databases
    bi = ModuleType("bw2io")
    bi.import_ecoinvent_release = MagicMock()
    dotenv = ModuleType("dotenv")
    dotenv.load_dotenv = MagicMock()
    monkeypatch.setitem(sys.modules, "bw2data", bd)
    monkeypatch.setitem(sys.modules, "bw2io", bi)
    monkeypatch.setitem(sys.modules, "dotenv", dotenv)
    monkeypatch.setenv("ECOINVENT_USERNAME", "user")
    monkeypatch.setenv("ECOINVENT_PASSWORD", "secret")

    spec = importlib.util.spec_from_file_location("bootstrap_ecoinvent_311", _SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module, bd, bi


class TestImportHasNoSideEffects:
    def test_import_does_not_touch_bw2data_or_bw2io(self, monkeypatch):
        _, bd, bi = _load(monkeypatch, databases=[])

        bd.projects.set_current.assert_not_called()
        bi.import_ecoinvent_release.assert_not_called()


class TestMain:
    def test_imports_single_process_when_database_missing(self, monkeypatch, capsys):
        module, bd, bi = _load(monkeypatch, databases=[])

        module.main()

        bd.projects.set_current.assert_called_once_with("dds-bootstrap-40")
        bi.import_ecoinvent_release.assert_called_once_with(
            version="3.11",
            system_model="cutoff",
            username="user",
            password="secret",
            use_mp=False,
        )
        assert "databases.db" in capsys.readouterr().out

    def test_skips_import_when_database_present(self, monkeypatch):
        module, _, bi = _load(monkeypatch, databases=["ecoinvent-3.11-cutoff"])

        module.main()

        bi.import_ecoinvent_release.assert_not_called()

    def test_missing_credentials_fail_fast(self, monkeypatch):
        module, _, _ = _load(monkeypatch, databases=[])
        monkeypatch.delenv("ECOINVENT_USERNAME")

        with pytest.raises(KeyError, match="ECOINVENT_USERNAME"):
            module.main()
