from pathlib import Path

from jarvis.personality.owner_name import OwnerName


class CoreCharacter:
    """The fixed character essay in `config/personality/core.md`, edited by the owner only.

    `jarvis init` writes the file from a preset. The file is read on every call, so an edit
    reaches the next session prompt. `text` fills every `{owner}` with the owner's label and
    every `{name}` with the assistant's name, by plain string replacement; `source` returns the
    file as written.
    """

    def __init__(self, path: Path, owner: OwnerName, name: str) -> None:
        self._path = path
        self._owner = owner
        self._name = name

    def text(self) -> str:
        """Returns the whole essay with its placeholders filled."""
        return self.source().replace("{owner}", self._owner.label).replace("{name}", self._name)

    def source(self) -> str:
        """Returns the whole essay as written in the file."""
        return self._path.read_text().strip()
