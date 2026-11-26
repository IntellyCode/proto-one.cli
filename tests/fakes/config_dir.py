from pathlib import Path

from jarvis.personality.preset import Preset

ROOT = Path(__file__).parents[2]
CONFIG = ROOT / "config"


def config_dir(tmp_path: Path) -> Path:
    """Returns a config directory linking every entry of `config/` but `personality/`.

    Its `personality/` holds `core.md` with the essay of the jarvis preset.
    """
    root = tmp_path / "config"
    root.mkdir()
    for entry in CONFIG.iterdir():
        if entry.name != "personality":
            (root / entry.name).symlink_to(entry)
    personality = root / "personality"
    personality.mkdir()
    (personality / "core.md").write_text(Preset(CONFIG / "presets" / "jarvis.md").essay)
    return root
