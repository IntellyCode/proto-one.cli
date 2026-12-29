import asyncio
import datetime
import time
from collections.abc import Awaitable, Callable
from zoneinfo import ZoneInfo

from loguru import logger

TICK_S = 30.0
"""The wait between two looks at the wall clock, in seconds."""
LATE_S = 300.0
"""How late a night may be noticed and still count, in seconds: a Mac asleep at the set time
that wakes later than this lets the night go."""


class NightClock:
    """Tells when the set time of day passes while Jarvis is running and awake.

    Each wait is for the first time `at` strictly after its start, read off the wall clock, so a
    start just past the set time waits for the next day, and a time that a daylight-saving change
    repeats counts once.

    Args:
        at: The local time of day.
        zone: The zone `at` is in; None stands for the system's.
        now: The clock, in epoch seconds.
        sleep: Waits the given seconds.
    """

    def __init__(
        self,
        at: datetime.time,
        zone: ZoneInfo | None,
        now: Callable[[], float] = time.time,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ):
        self._at = at
        self._zone = zone
        self._now = now
        self._sleep = sleep

    async def night(self):
        """Returns when the next set time arrives on time; a night noticed late is let go."""
        while True:
            due = self._after(self._now())
            while self._now() < due:
                await self._sleep(TICK_S)
            if self._now() - due <= LATE_S:
                return
            logger.debug("Night let go: late_s={:.0f}", self._now() - due)

    def _after(self, ts: float) -> float:
        """Returns the first set time after `ts`, in epoch seconds."""
        day = datetime.datetime.fromtimestamp(ts, self._zone).date()
        while True:
            due = datetime.datetime.combine(day, self._at, self._zone).timestamp()
            if due > ts:
                return due
            day += datetime.timedelta(days=1)
