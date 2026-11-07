from pathlib import Path

import pytest

from jarvis.config import JarvisConfig

ROOT = Path(__file__).parents[2]


@pytest.fixture
def config(tmp_path: Path) -> JarvisConfig:
    config = JarvisConfig.load(ROOT / "config" / "jarvis.yaml")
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
    narrator = config.narrator.model_copy(update={"enabled": False})
    bridge = config.bridge.model_copy(update={"enabled": False})
    return config.model_copy(update={"paths": paths, "narrator": narrator, "bridge": bridge})
