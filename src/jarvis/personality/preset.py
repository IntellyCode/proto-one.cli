from pathlib import Path

import yaml


class Preset:
    """A character preset under `config/presets/`: front matter, then the character essay.

    The front matter between the opening `---` lines holds `aliases`, the known mishearings of
    the assistant's name. The body opens with a `# ` title line naming the preset; `essay` is the
    body below it, the text `jarvis init` writes to `core.md`, placeholders as written.
    """

    def __init__(self, path: Path) -> None:
        _, front, body = path.read_text().split("---\n", 2)
        self.aliases: list[str] = yaml.safe_load(front)["aliases"]
        self.essay = body.split("\n", 1)[1].strip() + "\n"
