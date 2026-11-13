from functools import partialmethod
from pathlib import Path

import pytest
from prompt_toolkit.patch_stdout import StdoutProxy

from jarvis.config import JarvisConfig
from jarvis.turns.prosody_meter import ProsodyMeter
from tests.db_template import build

ROOT = Path(__file__).parents[1]


@pytest.fixture(scope="session")
def base_config() -> JarvisConfig:
    """The repository defaults, loaded once for the session."""
    return JarvisConfig.load(ROOT / "config" / "jarvis.yaml")


@pytest.fixture(scope="session")
def migrated_database(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A database the production open migrates once, for tests to copy."""
    return build(tmp_path_factory.mktemp("migrated") / "jarvis.db")


@pytest.fixture(scope="session", autouse=True)
def warm_prosody():
    """Compiles the pitch kernels once for the session."""
    ProsodyMeter().warm()


@pytest.fixture(autouse=True)
def immediate_stdout_flush(monkeypatch: pytest.MonkeyPatch):
    """Flushes prompt_toolkit's patched stdout at once, with no pause between writes."""
    monkeypatch.setattr(
        StdoutProxy, "__init__", partialmethod(StdoutProxy.__init__, sleep_between_writes=0.0)
    )
