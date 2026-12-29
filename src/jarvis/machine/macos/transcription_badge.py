import asyncio
import math
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from loguru import logger

from jarvis.helpers.helper import Helper
from jarvis.helpers.helper_error import HelperError

LEVEL_INTERVAL_S = 0.05
FLOOR_DB = -55.0
SPAN_DB = 40.0
STATES = ("recording", "finishing", "pasted", "hidden")


class TranscriptionBadge:
    """The floating badge that shows a transcription recording, drawn by its own helper.

    `start()` launches `jarvis.machine.macos.badge_helper` in the background; it stays hidden
    until a state arrives and remembers its place in `position_file`. `state(name)` sends one of
    `STATES`, and `level(rms)` sends the block's level mapped from `FLOOR_DB` over `SPAN_DB`
    decibels onto 0 to 1, at most once every `LEVEL_INTERVAL_S` seconds. The helper restarts
    when it dies, within the toolkit's budget; calls while it is away are dropped.
    """

    def __init__(
        self,
        position_file: Path,
        helper_factory: Callable[..., Helper] = Helper,
        now: Callable[[], float] = time.monotonic,
    ):
        self._position_file = position_file
        self._helper_factory = helper_factory
        self._now = now
        self._helper: Helper | None = None
        self._starting: asyncio.Task[None] | None = None
        self._last_level = -math.inf

    async def start(self):
        """Launches the helper in the background and returns."""
        self._helper = self._helper_factory(
            name="badge",
            module="jarvis.machine.macos.badge_helper",
            spec={"position_file": str(self._position_file)},
            on_ready=lambda payload: None,
            on_failed=lambda text: None,
        )
        self._starting = asyncio.create_task(self._launch(self._helper), name="badge")

    def state(self, name: str):
        """Shows the badge in state `name`, or hides it for `hidden`."""
        if name not in STATES:
            raise ValueError(f"unknown badge state {name!r}")
        self._send({"state": name})

    def level(self, rms: float):
        """Sends the level of one microphone block, rate-limited."""
        moment = self._now()
        if moment - self._last_level < LEVEL_INTERVAL_S:
            return
        self._last_level = moment
        db = 20 * math.log10(max(rms, 1e-6))
        self._send({"level": round(min(1.0, max(0.0, (db - FLOOR_DB) / SPAN_DB)), 3)})

    async def close(self):
        """Waits for the start to finish and ends the helper; later calls return."""
        helper, self._helper = self._helper, None
        if helper is None:
            return
        await self._starting
        await asyncio.to_thread(helper.close)

    async def _launch(self, helper: Helper):
        try:
            await asyncio.to_thread(helper.start)
        except HelperError as error:
            logger.error("Transcription badge failed to start: {}", error)

    def _send(self, message: dict[str, Any]):
        if self._helper is not None:
            self._helper.send(message)
