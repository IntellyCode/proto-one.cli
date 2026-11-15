from functools import partialmethod
from pathlib import Path

import pytest
from prompt_toolkit.patch_stdout import StdoutProxy

from jarvis.audio import voice_processing_engine
from jarvis.config import JarvisConfig
from tests.db_template import build

ROOT = Path(__file__).parents[1]


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    """Gives each test marked `models`, `sdk` or `perf` a 600 s time limit."""
    for item in items:
        if any(item.get_closest_marker(name) for name in ("models", "sdk", "perf")):
            item.add_marker(pytest.mark.timeout(600))


@pytest.fixture(scope="session")
def base_config() -> JarvisConfig:
    """The repository defaults, loaded once for the session."""
    return JarvisConfig.load(ROOT / "config" / "jarvis.yaml")


@pytest.fixture(scope="session")
def migrated_database(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A database the production open migrates once, for tests to copy."""
    return build(tmp_path_factory.mktemp("migrated") / "jarvis.db")


@pytest.fixture(autouse=True)
def immediate_stdout_flush(monkeypatch: pytest.MonkeyPatch):
    """Flushes prompt_toolkit's patched stdout at once, with no pause between writes."""
    monkeypatch.setattr(
        StdoutProxy, "__init__", partialmethod(StdoutProxy.__init__, sleep_between_writes=0.0)
    )


@pytest.fixture(autouse=True)
def no_audio_engine(monkeypatch: pytest.MonkeyPatch):
    """Fails the test that allocates a real `AVAudioEngine`."""

    class GuardedEngine:
        """Allocation fails its test."""

        @staticmethod
        def alloc():
            pytest.fail("a test reached the real AVAudioEngine")

    monkeypatch.setattr(voice_processing_engine, "AVAudioEngine", GuardedEngine)
