from pathlib import Path

from jarvis.app.claude_md_section import ClaudeMdSection


class Initializer:
    """The first-install steps of `jarvis init`.

    `run` performs each step in order and returns one line per step. Further first-install steps
    join `run`. The one step today adds the Jarvis section to the owner's `claude_md` file when it
    is missing, so a second run changes nothing.
    """

    def __init__(self, claude_md: Path) -> None:
        self._claude_md = claude_md

    def run(self) -> list[str]:
        """Runs every step and returns what each did."""
        added = ClaudeMdSection().ensure(self._claude_md)
        if added:
            return [f"Added the Jarvis section to {self._claude_md}"]
        return [f"{self._claude_md} already holds the Jarvis section"]
