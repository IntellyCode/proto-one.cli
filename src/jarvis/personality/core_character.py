from pathlib import Path


class CoreCharacter:
    """The fixed character sheet in `config/personality/core.md`, edited by the owner only.

    The file is read on every call, so an edit reaches the next session prompt.
    """

    def __init__(self, path: Path) -> None:
        self._path = path

    def text(self) -> str:
        """Returns the whole character sheet."""
        return self._path.read_text().strip()

    def sections(self, titles: list[str]) -> str:
        """Returns the named `## ` sections, each with its heading, in file order."""
        chunks = self.text().split("\n## ")[1:]
        named = [chunk for chunk in chunks if chunk.split("\n", 1)[0] in titles]
        return "\n\n".join(f"## {chunk.strip()}" for chunk in named)

    def section(self, title: str) -> str:
        """Returns the body of the `## <title>` section of the character sheet."""
        body = self.text().split(f"\n## {title}\n", 1)[1]
        return body.split("\n## ", 1)[0].strip()
