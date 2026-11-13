import pytest

from jarvis.turns.prosody_meter import ProsodyMeter


@pytest.fixture(scope="session", autouse=True)
def warm_prosody():
    """Compiles the pitch kernels once for the session."""
    ProsodyMeter().warm()
