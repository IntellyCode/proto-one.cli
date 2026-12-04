from pathlib import Path

from jarvis.memory.memory_folder import MemoryFolder
from jarvis.personality.owner_name import OwnerName

DEFAULTS_HEADING = "# How you speak and act by default"
MEMORY_OPENING = (
    "Your memory refines the default preferences above and decides wherever they differ. "
    "A proposed rule waits for the owner's word: when he confirms or drops one, say so in one "
    "sentence, and the memory pass records it."
)


class StandingSections:
    """The two sections that hold how System 1 and its agents speak and act.

    `text()` returns `# How you speak and act by default` with the whole defaults file at
    `defaults_path`, then `# What you remember about <owner>`, opening with `MEMORY_OPENING` and
    holding the memory file of `folder` whole. `<owner>` is the owner's label. A section whose file
    is absent or empty is left out, and `text()` returns None when both are. Both files are read
    on each call.
    """

    def __init__(self, folder: MemoryFolder, defaults_path: Path, owner: OwnerName):
        self._folder = folder
        self._defaults_path = defaults_path
        self._owner = owner

    def text(self) -> str | None:
        """Returns the defaults section and the memory section, None while both are empty."""
        sections = []
        defaults = self._defaults_path.read_text().strip() if self._defaults_path.is_file() else ""
        if defaults:
            sections.append(f"{DEFAULTS_HEADING}\n\n{defaults}")
        memory = self._folder.memory().strip()
        if memory:
            heading = f"# What you remember about {self._owner.label}"
            sections.append(f"{heading}\n\n{MEMORY_OPENING}\n\n{memory}")
        return "\n\n".join(sections) or None
