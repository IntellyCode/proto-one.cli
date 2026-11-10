from collections import Counter

from jarvis.contracts import Memory, MemoryKind
from jarvis.memory.memory_repository import MemoryRepository

INDEX_KINDS: list[MemoryKind] = ["episode", "fact", "stance", "gist"]


class MemoryIndex:
    """The table of contents of memory: one line per topic the stored memories cover.

    A topic is an episode's `attrs.topics`, a fact's `attrs.subject`, a stance's `attrs.topic`
    or a gist's `attrs.title`; topics that differ only in case are one topic. The index covers
    the active shared memories outside the core and the flagged ones. Each line names the topic
    and how many memories of each kind it holds, `<topic> | 2 episodes, 1 fact`, and the lines
    run from the topic with the newest memory to the oldest.
    """

    def __init__(self, memories: MemoryRepository):
        self._memories = memories

    async def lines(self) -> list[str]:
        """Returns the index lines, newest topic first."""
        names: dict[str, str] = {}
        kinds: dict[str, Counter[str]] = {}
        newest: dict[str, float] = {}
        for memory in await self._memories.by_kind(INDEX_KINDS):
            if (
                memory.core_rank is not None
                or memory.visibility != "shared"
                or memory.attrs.get("flagged")
            ):
                continue
            for topic in _topics(memory):
                key = topic.casefold()
                names.setdefault(key, topic)
                kinds.setdefault(key, Counter())[memory.kind] += 1
                newest[key] = max(newest.get(key, 0.0), memory.created_ts)
        return [
            f"{names[key]} | "
            + ", ".join(f"{n} {kind}{'s' if n > 1 else ''}" for kind, n in kinds[key].items())
            for key in sorted(newest, key=lambda key: newest[key], reverse=True)
        ]


def _topics(memory: Memory) -> list[str]:
    match memory.kind:
        case "episode":
            topics = memory.attrs.get("topics", [])
        case "fact":
            topics = [memory.attrs.get("subject")]
        case "stance":
            topics = [memory.attrs.get("topic")]
        case _:
            topics = [memory.attrs.get("title")]
    return [topic.strip() for topic in topics if topic and topic.strip()]
