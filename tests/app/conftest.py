from pathlib import Path

import pytest

from jarvis.config import JarvisConfig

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
            "config_dir": ROOT / "config",
            "wiki_dir": wiki,
        }
    )
    voice = config.voice.model_copy(update={"enabled": False})
    responder = config.responder.model_copy(update={"warm_at_start": False})
    return config.model_copy(
        update={"paths": paths, "voice": voice, "responder": responder}
    )
