from pathlib import Path

import pytest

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
