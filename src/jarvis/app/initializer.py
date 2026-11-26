from pathlib import Path

from jarvis.app.claude_md_section import ClaudeMdSection
from jarvis.config import JarvisConfig
from jarvis.personality.preset import Preset


class Initializer:
    """The first-install steps of `jarvis init`.

    `run` performs each step in order and returns one line per step: it adds the Jarvis section
    to the owner's `claude_md` file when it is missing, and writes `config/personality/core.md`
    with the essay of `preset`. A second run with the same preset writes the same file. `step`
    names the step in progress.
    """

    def __init__(self, config: JarvisConfig, claude_md: Path, preset: Path) -> None:
        self._config = config
        self._claude_md = claude_md
        self._preset = preset
        self.step = "the Jarvis section of CLAUDE.md"

    def claude_md(self) -> str:
        """Adds the Jarvis section to `claude_md` when missing and returns what it did."""
        if ClaudeMdSection().ensure(self._claude_md):
            return f"Added the Jarvis section to {self._claude_md}"
        return f"{self._claude_md} already holds the Jarvis section"

    async def run(self) -> list[str]:
        """Runs every step after the CLAUDE.md step and returns what each did."""
        self.step = "the character essay core.md"
        preset = Preset(self._preset)
        core_path = self._config.paths.config_dir / "personality" / "core.md"
        core_path.parent.mkdir(parents=True, exist_ok=True)
        core_path.write_text(preset.essay)
        return [f"Wrote {core_path} from {self._preset}"]
