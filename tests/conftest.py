from functools import partialmethod
from pathlib import Path

import pytest
from prompt_toolkit.patch_stdout import StdoutProxy

from jarvis.config import JarvisConfig
from tests.db_template import build

ROOT = Path(__file__).parents[1]


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    """Gives each test marked `models`, `sdk` or `perf` a 600 s time limit."""
    for item in items:
        if any(item.get_closest_marker(name) for name in ("models", "sdk", "perf")):
            item.add_marker(pytest.mark.timeout(600))


@pytest.fixture(scope="session")
def base_config(tmp_path_factory: pytest.TempPathFactory) -> JarvisConfig:
    """The repository defaults, loaded once for the session, for tests.

    The global keys are off, and the memory pass is off over a scratch skills folder.
    """
    config = JarvisConfig.load(ROOT / "config" / "jarvis.yaml")
    skills = tmp_path_factory.mktemp("skills")
    return config.model_copy(
        update={
            "ui": config.ui.model_copy(update={"global_keys": None}),
            "memory_file": config.memory_file.model_copy(
                update={"enabled": False, "skills_dir": skills}
            ),
        }
    )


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
def claude_config_dir(
    request: pytest.FixtureRequest,
    tmp_path_factory: pytest.TempPathFactory,
    monkeypatch: pytest.MonkeyPatch,
):
    """Points Claude Code's config directory, and so every session transcript path, at a tmp dir.

    A test marked `sdk` keeps the real config directory, which holds the login its CLI needs;
    its sessions run in a tmp cwd, so their transcripts sit in a project folder of their own.
    """
    root = tmp_path_factory.mktemp("claude_config")
    if request.node.get_closest_marker("sdk") is None:
        monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(root))
    return root
