import shutil
from contextlib import contextmanager
from pathlib import Path

import pytest

from jarvis.memory import database as database_module
from jarvis.memory.database import _connect

PRAGMAS = database_module.SCHEMA[: database_module.SCHEMA.index("CREATE")] + (
    "PRAGMA synchronous = OFF;\n"
    "PRAGMA journal_mode = MEMORY;\n"
)


def build(path: Path) -> Path:
    """Applies the schema to a fresh database at `path` and returns the path."""
    path.parent.mkdir(parents=True, exist_ok=True)
    _connect(path, path.parent / "backups", None).close()
    return path


@contextmanager
def preopened(template: Path, path: Path, monkeypatch: pytest.MonkeyPatch):
    """Puts a copy of `template` at `path` and yields with the open applying only its pragmas."""
    path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(template, path)
    with monkeypatch.context() as patch:
        patch.setattr(database_module, "SCHEMA", PRAGMAS)
        yield
