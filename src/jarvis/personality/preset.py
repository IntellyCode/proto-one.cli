from pathlib import Path

import yaml


def preset_path(config_dir: Path, preset: str) -> Path:
    """Returns the character preset `<preset>.md` under `config_dir/presets`."""
    return config_dir / "presets" / f"{preset}.md"


def default_preferences_path(config_dir: Path, preset: str) -> Path:
    """Returns the default standing preferences `<preset>.preferences.md` beside the preset."""
    return config_dir / "presets" / f"{preset}.preferences.md"


def reflex_path(config_dir: Path, preset: str) -> Path:
    """Returns the reflex phrases `<preset>.reflex.yaml` beside the preset."""
    return config_dir / "presets" / f"{preset}.reflex.yaml"


class Preset:
    """A character preset under `config/presets/`: front matter, then the character essay.

    The front matter between the opening `---` lines holds `aliases`, the known mishearings of
    the assistant's name. The body opens with a `# ` title line naming the preset; `essay` is the
    body below it, with placeholders as written.
    """

    def __init__(self, path: Path) -> None:
        _, front, body = path.read_text(encoding="utf-8").split("---\n", 2)
        self.aliases: list[str] = yaml.safe_load(front)["aliases"]
        self.essay = body.split("\n", 1)[1].strip() + "\n"
