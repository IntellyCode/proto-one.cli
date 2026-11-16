import time
from collections import deque
from collections.abc import Callable

from jarvis.bus import EventBus
from jarvis.contracts import WorkerStream, WorkerStreamKind


class WorkerFeed:
    """The stream of every worker task, kept for the worker view.

    `add` numbers an entry within its task, keeps it in the task's ring of the latest `size`
    entries and publishes it on the bus as a `WorkerStream`. `entries` returns a task's ring,
    oldest first. The ring is display state; the worker's session holds its own context.
    """

    def __init__(self, bus: EventBus, size: int, clock: Callable[[], float] = time.time):
        self._bus = bus
        self._size = size
        self._clock = clock
        self._rings: dict[str, deque[WorkerStream]] = {}
        self._seq: dict[str, int] = {}

    def add(
        self, task_id: str, core: str | None, kind: WorkerStreamKind, text: str,
        is_error: bool = False, agent: str | None = None,
    ) -> WorkerStream:
        """Keeps and publishes one entry of the task's stream and returns it.

        `agent` names the sub-agent the entry belongs to; the worker's own entries leave it unset.
        """
        seq = self._seq.get(task_id, 0) + 1
        self._seq[task_id] = seq
        entry = WorkerStream(ts=self._clock(), task_id=task_id, core=core, seq=seq,
                             kind=kind, text=text, is_error=is_error, agent=agent)
        self._rings.setdefault(task_id, deque(maxlen=self._size)).append(entry)
        self._bus.publish(entry)
        return entry

    def entries(self, task_id: str) -> list[WorkerStream]:
        """Returns the task's kept entries, oldest first."""
        return list(self._rings.get(task_id, ()))
