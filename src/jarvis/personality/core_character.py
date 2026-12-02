from pathlib import Path

from jarvis.personality.owner_name import OwnerName
from jarvis.personality.preset import Preset


class CoreCharacter:
    """The fixed character essay of a preset file, read on every call.

    `path` is the preset file `config/presets/<preset>.md`; the essay is the body below its
    front matter and title line. `text` fills every `{owner}` with the owner's label and every
    `{name}` with the assistant's name, by plain string replacement; `source` returns the essay
    as written in the file.
    """

    def __init__(self, path: Path, owner: OwnerName, name: str) -> None:
        self._path = path
        self._owner = owner
        self._name = name

    def text(self) -> str:
        """Returns the whole essay with its placeholders filled."""
        return self.source().replace("{owner}", self._owner.label).replace("{name}", self._name)

    def source(self) -> str:
        """Returns the whole essay as written in the preset file."""
        return Preset(self._path).essay.strip()
