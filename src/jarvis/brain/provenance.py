from collections.abc import Callable

from jarvis.contracts import IdentityBand, Memory, RecalledItem, TurnRecord
from jarvis.memory.memory_repository import MemoryRepository
from jarvis.memory.person_store import PersonStore
from jarvis.memory.retriever import Retriever
from jarvis.memory.task_store import TaskStore
from jarvis.memory.turn_log import TurnLog

TRACE_K = 10


class Provenance:
    """Where a belief comes from: the memories and gists `recall_deep` finds for a claim.

    Each item arrives with its source. A memory traces to the first of its source turns (the
    conversation's date and the speaker's name), to the wiki page of a gist, or to the worker
    task named by `attrs.origin` with the task's question and sources; a turn hit traces to its
    own date and speaker; a day rollup traces to the day of the first episode it cites.

    Args:
        retriever: The memory retriever whose `recall_deep` finds the items.
        memories: The memory repository, which reads the item of a memory hit.
        turns: The turn log, which reads the turn of a turn hit.
        tasks: The task store, which reads the task named by `attrs.origin`.
        persons: The person store, which reads the speaker's name.
        day_text: Renders a wall-clock time as the words of its day.
    """

    def __init__(
        self,
        retriever: Retriever,
        memories: MemoryRepository,
        turns: TurnLog,
        tasks: TaskStore,
        persons: PersonStore,
        day_text: Callable[[float], str],
    ) -> None:
        self._retriever = retriever
        self._memories = memories
        self._turns = turns
        self._tasks = tasks
        self._persons = persons
        self._day_text = day_text

    async def trace(
        self, claim: str, present: dict[str, IdentityBand], turn_text: str
    ) -> list[str]:
        """Returns one line per memory or past turn `recall_deep` finds for `claim`.

        Each line holds the item, its text whole and where it came from. An item with no
        resolvable source names the source its attrs record.

        Args:
            claim: The belief to trace, in words.
            present: The identity band of each person present, by person id.
            turn_text: The words of the request the trace serves.

        Returns:
            The trace lines, highest score first; empty when nothing matches.
        """
        items = await self._retriever.recall_deep(
            claim, None, None, TRACE_K, present=present, turn_text=turn_text
        )
        return [await self._line(item) for item in items]

    async def _line(self, item: RecalledItem) -> str:
        if item.source == "turn":
            return await self._turn_line(item)
        [memory] = await self._memories.get([item.ref])
        return f"{memory.kind} {memory.id}: {memory.text} | from {await self._source(memory)}"

    async def _turn_line(self, item: RecalledItem) -> str:
        turn = await self._turns.get(item.ref)
        if turn is None:
            return (
                f"turn {item.ref}: {item.text} | from a conversation on "
                f"{self._day_text(item.created_ts)}"
            )
        return (
            f"turn {item.ref}: {item.text} | from a conversation on "
            f"{self._day_text(turn.t_start)}, said by {await self._speaker(turn)}"
        )

    async def _source(self, memory: Memory) -> str:
        attrs = memory.attrs
        origin = attrs.get("origin")
        page = attrs.get("page")
        if page:
            return f"the page {page}{await self._page_origin(origin)}"
        if isinstance(origin, str) and origin.startswith("worker:"):
            task_id = origin.split(":", 1)[1]
            task = await self._tasks.get(task_id)
            if task is None:
                return f"task {task_id}"
            sources = ", ".join(task.sources)
            return f"task {task_id} ({task.question}), sources: {sources}"
        turn_id = memory.source_turn_ids[0] if memory.source_turn_ids else attrs.get("turn_id")
        if turn_id is not None:
            turn = await self._turns.get(turn_id)
            if turn is not None:
                return (
                    f"a conversation on {self._day_text(turn.t_start)}, "
                    f"said by {await self._speaker(turn)}"
                )
        for ref in attrs.get("evidence_refs", []):
            found = await self._memories.get([ref])
            episode = found[0] if found else None
            if (
                episode is not None
                and episode.kind == "episode"
                and episode.attrs.get("t_start") is not None
            ):
                return (
                    f"a day of conversations on {self._day_text(episode.attrs['t_start'])}"
                )
        if attrs.get("conversation_id") is not None and attrs.get("t_start") is not None:
            return f"a conversation on {self._day_text(attrs['t_start'])}"
        return f"{attrs.get('source', 'unknown source')}"

    async def _page_origin(self, origin: object) -> str:
        if not isinstance(origin, str):
            return ""
        if origin.startswith("worker:"):
            task = await self._tasks.get(origin.split(":", 1)[1])
            if task is not None:
                return f", read for task {task.task_id}: {task.question}"
            return ""
        if origin.startswith("heartbeat:"):
            return ", read on your own"
        return ""

    async def _speaker(self, turn: TurnRecord) -> str:
        if turn.speaker == "assistant":
            return "you"
        person = None if turn.person_id is None else await self._persons.get(turn.person_id)
        if person is None:
            return "someone"
        if person.name:
            return person.name
        if person.guest_number is not None:
            return f"Guest {person.guest_number}"
        return "you"
