from pathlib import Path

ROOT = Path(__file__).parents[2]
CONFIG = ROOT / "config"


def config_dir(tmp_path: Path) -> Path:
    """Returns a config directory linking every entry of `config/`."""
    root = tmp_path / "config"
    root.mkdir()
    for entry in CONFIG.iterdir():
        (root / entry.name).symlink_to(entry)
    return root
