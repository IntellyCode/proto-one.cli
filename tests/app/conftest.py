from pathlib import Path

import pytest

from jarvis.config import JarvisConfig
from tests.fakes.config_dir import config_dir

ROOT = Path(__file__).parents[2]


@pytest.fixture
def config(base_config: JarvisConfig, tmp_path: Path) -> JarvisConfig:
    config = base_config
    wiki = tmp_path / "wiki"
    wiki.mkdir()
    paths = config.paths.model_copy(
        update={
            "data_dir": tmp_path / "data",
            "models_dir": tmp_path / "models",
            "config_dir": config_dir(tmp_path),
            "wiki_dir": wiki,
        }
    )
    responder = config.responder.model_copy(update={"warm_at_start": False})
    audio = config.audio.model_copy(update={"echo_cancel": False})
    return config.model_copy(
        update={"paths": paths, "responder": responder, "audio": audio}
    )
