from pathlib import Path

from jarvis.character.probe_writer import probe_header
from jarvis.personality.preset import Preset

ROOT = Path(__file__).parents[2]
CONFIG = ROOT / "config"
PROBES = ROOT / "tests" / "character" / "probes.yaml"


def config_dir(tmp_path: Path) -> Path:
    """Returns a config directory linking every entry of `config/` but `personality/`.

    Its `personality/` holds `core.md` with the essay of the jarvis preset and `probes.yaml`
    with the probe set of `tests/character/probes.yaml`.
    """
    root = tmp_path / "config"
    root.mkdir()
    for entry in CONFIG.iterdir():
        if entry.name != "personality":
            (root / entry.name).symlink_to(entry)
    personality = root / "personality"
    personality.mkdir()
    essay = Preset(CONFIG / "presets" / "jarvis.md").essay
    (personality / "core.md").write_text(essay)
    (personality / "probes.yaml").write_text(probe_header(essay.strip()) + PROBES.read_text())
    return root
