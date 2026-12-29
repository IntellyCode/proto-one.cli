import pytest

from jarvis.config import JarvisConfig
from tests.brain.conftest import (  # noqa: F401
    bus,
    character,
    config,
    gateway,
    memory,
    notes_of,
    prompts,
)
from tests.interpretation.samples import NOW, Clock, shipped

PROMPTS = ("noticing.md", "interpretation.md", "responder_interpretation.md", "reflector.md")


@pytest.fixture
def memory_pass() -> bool:
    """Whether the memory pass is on; a test overrides it."""
    return False


@pytest.fixture
def max_running() -> int:
    return 4


@pytest.fixture
def settings(request: pytest.FixtureRequest, memory_pass: bool, max_running: int) -> JarvisConfig:
    base = request.getfixturevalue("config")
    shipped(base, PROMPTS)
    section = base.experimental.interpretation.model_copy(update={"max_running": max_running})
    return base.model_copy(
        update={
            "experimental": base.experimental.model_copy(update={"interpretation": section}),
            "memory_file": base.memory_file.model_copy(update={"enabled": memory_pass}),
        }
    )


@pytest.fixture
def notes(settings: JarvisConfig):
    return notes_of(settings)


@pytest.fixture
def clock() -> Clock:
    return Clock(NOW)
