from jarvis.memory.memory_folder import MemoryFolder
from jarvis.personality import Personality

MEMORY_HEADING = (
    "## My memory\n"
    "What I learned about the owner in earlier conversations, kept by my memory pass after each "
    "conversation. A proposed rule waits for the owner's word: when he confirms or drops one, I "
    "say so in one sentence, and the pass records it."
)


class CoreLayers:
    """The layers every session prompt shares: the enclave and the owner's memory file.

    `enclave` is the whole essay of `core.md`; `memory` is `MEMORY.md` of `folder` whole, under
    its heading.
    """

    def __init__(self, personality: Personality, folder: MemoryFolder):
        self._personality = personality
        self._folder = folder

    def enclave(self) -> str:
        """Returns the whole essay of `core.md`."""
        return self._personality.core.text()

    def memory(self) -> str | None:
        """Returns the memory file whole under its heading, None while the file is empty."""
        text = self._folder.memory().strip()
        return f"{MEMORY_HEADING}\n\n{text}" if text else None
