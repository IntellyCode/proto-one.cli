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


async def test_a_local_file_made_during_the_run_is_checked(tmp_path: Path):
    defaults = tmp_path / "jarvis.yaml"
    defaults.write_text(DEFAULTS.read_text())
    check = ReloadPreflight(tmp_path, [defaults])
    (tmp_path / "local.yaml").write_text("listen:\n  idle_sec: 5\n")
    assert "unknown setting listen.idle_sec" in await check.check()


async def test_a_run_started_on_a_named_file_checks_that_file(tmp_path: Path):
    defaults, named = tmp_path / "jarvis.yaml", tmp_path / "named.yaml"
    defaults.write_text(DEFAULTS.read_text())
    named.write_text("")
    (tmp_path / "local.yaml").write_text("listen:\n  idle_sec: 5\n")
    assert await ReloadPreflight(tmp_path, [defaults, named]).check() is None
