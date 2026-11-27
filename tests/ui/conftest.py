import pytest
from textual import _wait


@pytest.fixture(autouse=True)
def fast_idle(monkeypatch: pytest.MonkeyPatch):
    """Checks for an idle app every millisecond while the pilot waits."""
    monkeypatch.setattr(_wait, "SLEEP_GRANULARITY", 0.001)

