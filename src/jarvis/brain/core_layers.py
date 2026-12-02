from jarvis.memory.merged_memory import MergedMemory
from jarvis.personality import Personality
from jarvis.skills.skills import Skills

MEMORY_HEADING = (
    "## My memory\n"
    "What I learned about the owner in earlier conversations, kept by my memory pass. A proposed "
    "rule waits for the owner's word: when he confirms or drops one, I "
    "say so in one sentence, and the pass records it."
)


class CoreLayers:
    """The layers every session prompt shares: the enclave, the owner's memory file and skills.

    `enclave` is the whole character essay; `memory` is the merged memory text of `memory`
    whole, under its heading; `skills` names the owner's skills.
    """

    def __init__(self, personality: Personality, memory: MergedMemory, skills: Skills):
        self._personality = personality
        self._memory = memory
        self._skills = skills

    def enclave(self) -> str:
        """Returns the whole character essay."""
        return self._personality.core.text()

    def memory(self) -> str | None:
        """Returns the merged memory text whole under its heading, None while it is empty."""
        text = self._memory.text()
        return f"{MEMORY_HEADING}\n\n{text}" if text else None

    def skills(self) -> str | None:
        """Returns the owner's skills listing, None while no skill exists."""
        return self._skills.listing()
