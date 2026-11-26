import re
from pathlib import Path

from jarvis.personality.owner_name import OwnerName

PARADIGM = "PARADIGM.md"
HEADER = re.compile(r"\A---\nparadigm: (common|mind)\n---\n")
PART = re.compile(r"^## (Common|Mind)\n", re.MULTILINE)
INCLUDE = re.compile(r"^\{include: ([a-z_]+)\}$", re.MULTILINE)


class PromptLibrary:
    """The role prompts in `config/prompts/`, assembled with the paradigm and the owner's name.

    A prompt that opens with the header `---`, `paradigm: <part>`, `---` is preceded by the
    common part of `PARADIGM.md`, followed by its mind part for `mind`; `common` takes the
    common part alone. The header leaves the rendered prompt, and a
    prompt without it renders as written. A line `{include: <name>}` becomes the text of
    `<name>.md`, so prompts share one file, such as `decision_making.md`. Every `{owner}`
    becomes the label of `owner` at the call and every `{name}` becomes `name`, both by plain
    string replacement, so every other brace stays as written. Each call reads the files again,
    so an edit or a learned name reaches the next session.
    """

    def __init__(self, prompts_dir: Path, run_dir: Path, owner: OwnerName, name: str):
        self._prompts_dir = prompts_dir
        self._rendered_dir = run_dir / "prompts"
        self._owner = owner
        self._name = name

    def text(self, name: str) -> str:
        """Returns `<prompts_dir>/<name>.md` with its paradigm parts and its braces filled.

        Every `{owner}` becomes the owner's label and every `{name}` the assistant's name, by
        plain string replacement.
        """
        body = (self._prompts_dir / f"{name}.md").read_text()
        header = HEADER.match(body)
        if header:
            body = self._paradigm(header[1]) + body[header.end() :]
        body = INCLUDE.sub(self._included, body)
        return body.replace("{owner}", self._owner.label).replace("{name}", self._name)

    def file(self, name: str) -> Path:
        """Writes the rendered prompt `name` to `<run_dir>/prompts/<name>.md`.

        Returns:
            The absolute path of the written file.
        """
        self._rendered_dir.mkdir(parents=True, exist_ok=True)
        path = (self._rendered_dir / f"{name}.md").absolute()
        path.write_text(self.text(name))
        return path

    def _included(self, line: re.Match[str]) -> str:
        return (self._prompts_dir / f"{line[1]}.md").read_text().strip()

    def _paradigm(self, part: str) -> str:
        parts = _parts((self._prompts_dir / PARADIGM).read_text())
        chosen = [parts["Common"]] if part == "common" else [parts["Common"], parts[part.title()]]
        return "".join(f"{text}\n\n" for text in chosen)


def _parts(text: str) -> dict[str, str]:
    """Returns the text of every `## Common` and `## Mind` part of `text`."""
    headings = list(PART.finditer(text))
    return {
        match[1]: text[
            match.end() : headings[index + 1].start() if index + 1 < len(headings) else None
        ].strip()
        for index, match in enumerate(headings)
    }
