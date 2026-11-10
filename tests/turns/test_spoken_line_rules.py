import subprocess
import sys

import pytest


@pytest.mark.parametrize(
    "module",
    [
        "jarvis.turns.spoken_line_rules",
        "jarvis.app",
        "jarvis.voice",
    ],
)
def test_module_imports_in_a_fresh_interpreter(module):
    result = subprocess.run(
        [sys.executable, "-c", f"import {module}"],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
