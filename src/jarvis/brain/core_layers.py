from jarvis.memory.memory_folder import MemoryFolder
from jarvis.personality import Personality
from jarvis.skills.skills import Skills

MEMORY_HEADING = (
    "## My memory\n"
    "What I learned about the owner in earlier conversations, kept by my memory pass after each "
    "conversation. A proposed rule waits for the owner's word: when he confirms or drops one, I "
    "say so in one sentence, and the pass records it."
)


class CoreLayers:
    """The layers every session prompt shares: the enclave, the owner's memory file and skills.

    `enclave` is the whole essay of `core.md`; `memory` is `MEMORY.md` of `folder` whole, under
    its heading; `skills` names the owner's skills.
    """

    def __init__(self, personality: Personality, folder: MemoryFolder, skills: Skills):
        self._personality = personality
        self._folder = folder
        self._skills = skills

    def enclave(self) -> str:
        """Returns the whole essay of `core.md`."""
        return self._personality.core.text()

    def memory(self) -> str | None:
        """Returns the memory file whole under its heading, None while the file is empty."""
        text = self._folder.memory().strip()
        return f"{MEMORY_HEADING}\n\n{text}" if text else None

    def skills(self) -> str | None:
        """Returns the owner's skills listing, None while no skill exists."""
        return self._skills.listing()
