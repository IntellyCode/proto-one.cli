import asyncio
import time
from collections.abc import Awaitable, Callable

from loguru import logger

from jarvis.contracts import Intention, Notice, SignalLine
from jarvis.intentions.intention_store import IntentionStore
from jarvis.signals.signal_renderer import SignalRenderer

LATE_S = 1800.0


class IntentionClock:
    """Publishes a notice for each due clock intention and closes each one System 1 was told.

    `run` reads its clock as the run's start, then every `tick_s` reads the due intentions.
    A due intention whose id `told` returns closes as done. Every other one is published as a
    notice under its id, which waits until told. One due before the run's start says its time
    and that it came before Jarvis last started, and one due more than `LATE_S` ago says its
    time. An intention that fails to fire is logged and the others go on.
    """

    def __init__(
        self,
        store: IntentionStore,
        publish: Callable[[Notice], None],
        time_text: Callable[[float], str],
        told: Callable[[list[str]], Awaitable[set[str]]],
        clock: Callable[[], float] = time.time,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        tick_s: float = 15.0,
    ) -> None:
        self._store = store
        self._publish = publish
        self._time_text = time_text
        self._told = told
        self._started_ts: float | None = None
        self._clock = clock
        self._sleep = sleep
        self._tick_s = tick_s

    async def run(self) -> None:
        """Fires the due intentions, waits `tick_s`, and repeats until cancelled."""
        self._started_ts = self._clock()
        while True:
            await self._fire()
            await self._sleep(self._tick_s)

    async def _fire(self) -> None:
        now = self._clock()
        due = await self._store.due(now)
        if not due:
            return
        told = await self._told([intention.intention_id for intention in due])
        for intention in due:
            try:
                await self._handle(intention, now, told)
            except Exception:
                logger.exception("Intention {} failed to fire", intention.intention_id)

    async def _handle(self, intention: Intention, now: float, told: set[str]) -> None:
        if intention.intention_id in told:
            await self._store.close(intention.intention_id, "done", now)
            logger.debug(
                "Intention delivered: intention={} due_ts={} outcome=done",
                intention.intention_id,
                intention.due_ts,
            )
            return
        text = f"a reminder you held is due: {intention.text}"
        due_at = self._time_text(intention.due_ts)
        if intention.due_ts < self._started_ts:
            text += f" (it was due at {due_at}, before you last started)"
        elif now - intention.due_ts > LATE_S:
            text += f" (it was due at {due_at})"
        line = SignalRenderer().render([SignalLine(tag="Status", label=None, text=text)])
        self._publish(Notice(ts=now, key=intention.intention_id, kind="intention", text=line))
