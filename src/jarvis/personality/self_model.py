from jarvis.config.lessons_config import LessonsConfig
from jarvis.contracts import Memory
from jarvis.memory.memory_repository import MemoryRepository
from jarvis.personality.self_model_block import SelfModelBlock
from jarvis.personality.time_sense import TimeSense


class SelfModel:
    """The evolving self: principles, candidate rules and stances selected from memory.

    Rules are the `preference` and `lesson` memories at stage `principle` or `candidate`; they rank
    violated first, then by confidence. Each item renders as one line with its id: a rule as its
    imperative text, tagged `provisional` when it is a candidate and `violated Nx, last <date>`
    when it has violations; a stance as its text with its topic and confidence. A block holds at
    most `max_injected` items and `max_injected_tokens` tokens at 4 characters per token.
    """

    def __init__(self, memories: MemoryRepository, time: TimeSense, config: LessonsConfig):
        self._memories = memories
        self._time = time
        self._max_items = config.max_injected
        self._max_chars = 4 * config.max_injected_tokens

    async def for_session(self) -> SelfModelBlock:
        """Returns the self-model block of a session prompt.

        It holds up to 6 principles about style scoped `global`, up to 3 explicit candidates and
        the 10 most recently touched active stances, in that order.
        """
        flagged = await self._memories.flagged_ids()
        rules = [
            memory
            for memory in await self._memories.by_kind(["preference", "lesson"])
            if not _excluded(memory, flagged)
        ]
        principles = [
            memory
            for memory in rules
            if memory.attrs["stage"] == "principle"
            and memory.attrs["about"] == "style"
            and "global" in memory.attrs["scope_tags"]
        ]
        candidates = [
            memory
            for memory in rules
            if memory.attrs["stage"] == "candidate" and memory.attrs["explicit"]
        ]
        stances = sorted(
            (
                memory
                for memory in await self._memories.by_kind(["stance"])
                if not _excluded(memory, flagged)
            ),
            key=lambda memory: memory.last_accessed_ts,
            reverse=True,
        )
        return self._block([*_ranked(principles)[:6], *_ranked(candidates)[:3], *stances[:10]])

    async def for_scope(self, tags: list[str], exclude: set[str]) -> SelfModelBlock:
        """Returns up to 4 principles or candidates whose scope tags meet `tags`.

        Args:
            tags: The scope tags of the turn or task.
            exclude: The ids already present in the prompt.

        Returns:
            The self-model block of the matching rules.
        """
        flagged = await self._memories.flagged_ids()
        matched = [
            memory
            for memory in await self._memories.by_kind(["preference", "lesson"])
            if memory.attrs["stage"] in ("principle", "candidate")
            and memory.id not in exclude
            and set(memory.attrs["scope_tags"]) & set(tags)
            and not _excluded(memory, flagged)
        ]
        return self._block(_ranked(matched)[:4])

    def _block(self, memories: list[Memory]) -> SelfModelBlock:
        lines = []
        ids = []
        chars = 0
        for memory in memories[: self._max_items]:
            line = self._line(memory)
            chars += len(line) + 1
            if chars > self._max_chars:
                break
            lines.append(line)
            ids.append(memory.id)
        return SelfModelBlock(text="\n".join(lines), ids=ids)

    def _line(self, memory: Memory) -> str:
        if memory.kind == "stance":
            return (
                f"- {memory.id}: {memory.text} (stance on {memory.attrs['topic']}, "
                f"confidence {memory.confidence:.2f})"
            )
        notes = []
        if memory.attrs["stage"] == "candidate":
            notes.append("provisional")
        violated = memory.attrs.get("times_violated", 0)
        if violated:
            last = self._time.local(memory.attrs["last_violated_ts"])
            notes.append(f"violated {violated}x, last {last:%Y-%m-%d}")
        suffix = f" ({', '.join(notes)})" if notes else ""
        return f"- {memory.id}: {memory.text}{suffix}"


def _excluded(memory: Memory, flagged: set[str]) -> bool:
    return bool(memory.attrs.get("flagged")) or (
        memory.kind == "stance"
        and bool(set(memory.attrs.get("evidence_refs", [])) & flagged)
    )


def _ranked(rules: list[Memory]) -> list[Memory]:
    return sorted(
        rules, key=lambda memory: (memory.attrs.get("times_violated", 0) == 0, -memory.confidence)
    )
