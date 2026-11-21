from pathlib import Path

from jarvis.config.paths_config import PathsConfig


def test_wiki_dir_expands_the_home_folder():
    paths = PathsConfig(
        data_dir=Path("data"),
        models_dir=Path("models"),
        config_dir=Path("config"),
        wiki_dir=Path("~/Documents"),
    )

    assert paths.wiki_dir == Path.home() / "Documents"
