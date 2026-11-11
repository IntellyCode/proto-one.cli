from pathlib import Path

import pytest

from jarvis.app import reload_preflight
from jarvis.app.reload_preflight import ReloadPreflight


async def test_code_that_imports_passes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(reload_preflight, "IMPORT_CHECK", "import json")
    assert await ReloadPreflight(tmp_path).check() is None


async def test_code_that_fails_to_import_returns_the_error_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(reload_preflight, "IMPORT_CHECK", "import module_that_is_absent")
    error = await ReloadPreflight(tmp_path).check()
    assert error == "ModuleNotFoundError: No module named 'module_that_is_absent'"
