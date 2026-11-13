import asyncio
import time
from collections.abc import Awaitable, Callable

from jarvis.bus import EventBus
from jarvis.contracts import WorkerNotice
from jarvis.workers.task_worker import TaskWorker


class WorkerSupervisor:
    """Watches running workers for quiet stretches.

    Every `tick_s` it compares each running, unquestioned session's latest activity with the
    clock; past `quiet_s` it publishes one `WorkerNotice(kind="quiet")` with the minutes and
    the last step line, and arms again when a new step arrives.
    """

    def __init__(
        self,
        worker: TaskWorker,
        bus: EventBus,
        quiet_s: float,
        clock: Callable[[], float] = time.time,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        tick_s: float = 30.0,
    ):
        self._worker = worker
        self._bus = bus
        self._quiet_s = quiet_s
        self._clock = clock
        self._sleep = sleep
        self._tick_s = tick_s
        self._noticed: dict[str, float] = {}

    async def run(self):
        """Watches the run's sessions on a fixed tick, forever."""
        while True:
            await self._sleep(self._tick_s)
            self._watch(self._clock())

    def _watch(self, now: float):
        for task_id, session in self._worker.sessions().items():
            if not session.busy or session.questions > 0 or session.stepped_in:
                continue
            quiet = now - session.last_activity
            if quiet < self._quiet_s or self._noticed.get(task_id) == session.last_activity:
                continue
            self._noticed[task_id] = session.last_activity
            step = self._worker.last_step(task_id)
            last_line = "" if step is None else step[1]
            minutes = int(quiet // 60)
            text = f"{task_id} quiet for {minutes} min; last step: {last_line or 'none yet'}"
            self._bus.publish(
                WorkerNotice(
                    ts=now,
                    task_id=task_id,
                    core=self._worker.core(task_id),
                    kind="quiet",
                    text=text,
                )
            )
