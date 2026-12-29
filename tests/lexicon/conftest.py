import json
from pathlib import Path

import pytest

from jarvis.config import JarvisConfig
from jarvis.config.lexicon_config import LexiconConfig
from jarvis.lexicon.ordinary_words import VOCABULARY, OrdinaryWords

PIECES = ["<unk>", "▁the", "▁um", "▁uh", "▁Um", "▁zorblax", "quuxen"]


@pytest.fixture
def lexicon_config(base_config: JarvisConfig) -> LexiconConfig:
    return base_config.lexicon


@pytest.fixture(scope="session")
def session_ordinary(tmp_path_factory: pytest.TempPathFactory) -> OrdinaryWords:
    models = tmp_path_factory.mktemp("models")
    (models / VOCABULARY).parent.mkdir(parents=True)
    (models / VOCABULARY).write_text(json.dumps({"joint": {"vocabulary": PIECES}}))
    return OrdinaryWords(models)


@pytest.fixture
def ordinary(session_ordinary: OrdinaryWords) -> OrdinaryWords:
    return session_ordinary


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    return tmp_path / "data"
