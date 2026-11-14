import random
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING

from loguru import logger

from jarvis.heartbeat.read_start import ReadStart
from jarvis.heartbeat.steer import Steer

if TYPE_CHECKING:
    from jarvis.heartbeat.heartbeat_outcome import HeartbeatOutcome
    from jarvis.heartbeat.steer_picker import SteerPicker
    from jarvis.heartbeat.steers import Steers


class Curiosity:
    """Starts the reads of one tick.

    `next_reads(count)` returns `count` read starts, and none while `paused()` holds. Each read
    draws against `steer_share` times the summed weight of the standing steers, at most 1:
    below it, the read goes to one standing steer, chosen in proportion to its weight, and
    starts at the page `SteerPicker` offers; every other read starts empty, and its model
    chooses what to read. `remember(start, page, outcome)` records a steered read, with the
    page that was read, on its steer.
    """

    def __init__(
        self,
        steers: "Steers",
        steering: "SteerPicker",
        paused: Callable[[], bool],
        steer_share: float,
        seed: int,
    ) -> None:
        self._steers = steers
        self._steering = steering
        self._paused = paused
        self._steer_share = steer_share
        self._random = random.Random(seed)

    async def next_reads(self, count: int) -> list[ReadStart]:
        """Returns `count` read starts, empty while reading is paused.

        Args:
            count: How many reads the tick runs at once.

        Returns:
            The read starts in the order they were chosen, empty while reading is paused.
        """
        if self._paused():
            logger.debug("Heartbeat held: reading paused")
            return []
        standing = await self._steers.standing()
        strength = min(1.0, sum(steer.weight for steer in standing))
        starts: list[ReadStart] = []
        taken: set[str] = set()
        for _ in range(count):
            start = await self._start(standing, strength, taken)
            if start.page is not None:
                taken.add(start.page.as_posix())
            starts.append(start)
        return starts

    async def remember(self, start: ReadStart, page: Path, outcome: "HeartbeatOutcome") -> None:
        """Records a steered read, with the page that was read, on its steer."""
        if start.steer is not None:
            await self._steers.record(start.steer.intention_id, page, outcome)

    async def _start(
        self, standing: list[Steer], strength: float, taken: set[str]
    ) -> ReadStart:
        if standing and self._random.random() < self._steer_share * strength:
            steer = self._random.choices(standing, weights=[s.weight for s in standing])[0]
            page = await self._steering.next_page(steer, taken)
            if page is not None:
                logger.info(
                    "Heartbeat starts at {} (steered by {}: {})",
                    page,
                    steer.intention_id,
                    steer.subject,
                )
                return ReadStart(page=page, steer=steer)
            logger.debug("Steer {} offers no page", steer.intention_id)
        logger.info("Heartbeat reads where its own curiosity leads")
        return ReadStart(page=None, steer=None)
