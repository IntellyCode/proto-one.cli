from jarvis.contracts import Memory
from jarvis.memory.memory_repository import MemoryRepository
from jarvis.personality.self_model_block import SelfModelBlock
from jarvis.personality.time_sense import TimeSense


class SelfModel:
    """The owner's rules that bear on one turn or task, selected from memory.

    Rules are the `preference` and `lesson` memories at stage `principle` or `candidate`; they rank
    violated first, then by confidence. Each rule renders as one line with its id and its
    imperative text, tagged `provisional` when it is a candidate and `violated Nx, last <date>`
    when it has violations.
    """

    def __init__(self, memories: MemoryRepository, time: TimeSense) -> None:
        self._memories = memories
        self._time = time

    async def for_scope(self, tags: list[str], exclude: set[str]) -> SelfModelBlock:
        """Returns up to 4 principles or candidates whose scope tags meet `tags`.

        Args:
            tags: The scope tags of the turn or task.
            exclude: The ids already present in the prompt.

        Returns:
            The self-model block of the matching rules.
        """
        matched = [
            memory
            for memory in await self._memories.by_kind(["preference", "lesson"])
            if memory.attrs["stage"] in ("principle", "candidate")
            and memory.id not in exclude
            and set(memory.attrs["scope_tags"]) & set(tags)
            and not memory.attrs.get("flagged")
        ]
        rules = _ranked(matched)[:4]
        return SelfModelBlock(
            text="\n".join(f"- {self.line(memory)}" for memory in rules),
            ids=[memory.id for memory in rules],
        )

    def line(self, memory: Memory) -> str:
        """Returns the line of the rule `memory`: its id, its text and its notes."""
        notes = []
        if memory.attrs["stage"] == "candidate":
            notes.append("provisional")
        violated = memory.attrs.get("times_violated", 0)
        if violated:
            last = self._time.local(memory.attrs["last_violated_ts"])
            notes.append(f"violated {violated}x, last {last:%Y-%m-%d}")
        suffix = f" ({', '.join(notes)})" if notes else ""
        return f"{memory.id}: {memory.text}{suffix}"


def _ranked(rules: list[Memory]) -> list[Memory]:
    return sorted(
        rules, key=lambda memory: (memory.attrs.get("times_violated", 0) == 0, -memory.confidence)
    )
