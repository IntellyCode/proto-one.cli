from typing import Literal

from jarvis.contracts import Memory, MemoryKind, SignalLine, SignalTag
from jarvis.memory.memory_index import MemoryIndex
from jarvis.memory.memory_repository import MemoryRepository
from jarvis.personality import Personality
from jarvis.signals.signal_renderer import SignalRenderer

Audience = Literal["mind", "reflection", "worker"]
PRINCIPLE_KINDS: frozenset[MemoryKind] = frozenset({"preference", "lesson"})
RENDERER = SignalRenderer()


class CoreLayers:
    """The layers every session prompt shares: the enclave, the learned core and the memory map.

    The enclave is the constitution sections of `core.md`, byte for byte. The learned core is
    the core memories in rank order, one `[Core]` line each: the learned principles, the
    memories of kind `preference` and `lesson`, read as their self-model lines, and the learned
    facts, every other core memory, read as `<id> | <kind> | <text>`. The memory map is one
    `[Index]` line per topic of the `MemoryIndex`. System 1 (`mind`) and the workers (`worker`)
    receive the enclave, the whole learned core and the memory map; System 2 (`reflection`)
    receives the enclave and the learned principles.
    """

    def __init__(
        self, personality: Personality, memories: MemoryRepository, sections: list[str]
    ):
        self._personality = personality
        self._memories = memories
        self._sections = sections
        self._index = MemoryIndex(memories)

    def enclave(self) -> str:
        """Returns the constitution sections of `core.md` byte for byte."""
        return self._personality.core.sections(self._sections)

    async def learned(self, audience: Audience) -> tuple[list[str], list[str]]:
        """Returns the learned parts of a session prompt for `audience` and the core ids in them.

        The parts are the `[Core]` lines, then the `[Index]` lines, each part present when it
        has lines. `reflection` receives the `[Core]` lines of the learned principles alone.

        Args:
            audience: The session the parts are for.

        Returns:
            The rendered parts and the ids of the core memories they carry, in rank order.
        """
        core = await self._memories.core()
        if audience == "reflection":
            core = [memory for memory in core if memory.kind in PRINCIPLE_KINDS]
        parts = []
        if core:
            parts.append(RENDERER.render([_line("Core", self._line(memory)) for memory in core]))
        if audience != "reflection" and (index := await self._index.lines()):
            parts.append(RENDERER.render([_line("Index", line) for line in index]))
        return parts, [memory.id for memory in core]

    def _line(self, memory: Memory) -> str:
        if memory.kind in PRINCIPLE_KINDS:
            return self._personality.self_model.line(memory)
        return f"{memory.id} | {memory.kind} | {memory.text}"


def _line(tag: SignalTag, text: str) -> SignalLine:
    return SignalLine(tag=tag, label=None, text=text)
