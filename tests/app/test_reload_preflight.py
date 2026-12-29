from pathlib import Path

import pytest

from jarvis.app import reload_preflight
from jarvis.app.reload_preflight import ReloadPreflight
from jarvis.cli import DEFAULTS


async def test_code_that_imports_passes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(reload_preflight, "START_CHECK", "import json")
    assert await ReloadPreflight(tmp_path).check() is None


async def test_code_that_fails_to_import_returns_the_error_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(reload_preflight, "START_CHECK", "import module_that_is_absent")
    error = await ReloadPreflight(tmp_path).check()
    assert error == "ModuleNotFoundError: No module named 'module_that_is_absent'"


async def test_a_settings_file_jarvis_refuses_returns_its_fault(tmp_path: Path):
    settings = tmp_path / "settings.yaml"
    settings.write_text("listen:\n  idle_sec: 5\n")
    error = await ReloadPreflight(tmp_path, [DEFAULTS, settings]).check()
    assert "unknown setting listen.idle_sec" in error
