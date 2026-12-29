import re
from pathlib import Path

from jarvis.personality.owner_name import OwnerName

INCLUDE = re.compile(r"^\{include: ([a-z_]+)\}$", re.MULTILINE)


class PromptLibrary:
    """The role prompts in `config/prompts/`, assembled with their shared parts and the names.

    A line `{include: <name>}` becomes the text of `<name>.md`, so prompts share one file, such
    as `paradigm.md` or `decision_making.md`. Every `{owner}` becomes the label of `owner` at
    the call and every `{name}` becomes `name`, both by plain string replacement, so every other
    brace stays as written. Each call reads the files again, so an edit or a learned name
    reaches the next session.
    """

    def __init__(self, prompts_dir: Path, run_dir: Path, owner: OwnerName, name: str):
        self._prompts_dir = prompts_dir
        self._rendered_dir = run_dir / "prompts"
        self._owner = owner
        self._name = name

    def text(self, name: str) -> str:
        """Returns `<prompts_dir>/<name>.md` with its includes and its braces filled.

        Every `{owner}` becomes the owner's label and every `{name}` the assistant's name, by
        plain string replacement.
        """
        body = INCLUDE.sub(
            self._included, (self._prompts_dir / f"{name}.md").read_text(encoding="utf-8")
        )
        return body.replace("{owner}", self._owner.label).replace("{name}", self._name)

    def file(self, name: str) -> Path:
        """Writes the rendered prompt `name` to `<run_dir>/prompts/<name>.md`.

        Returns:
            The absolute path of the written file.
        """
        self._rendered_dir.mkdir(parents=True, exist_ok=True)
        path = (self._rendered_dir / f"{name}.md").absolute()
        path.write_text(self.text(name), encoding="utf-8")
        return path

    def _included(self, line: re.Match[str]) -> str:
        return (self._prompts_dir / f"{line[1]}.md").read_text(encoding="utf-8").strip()
