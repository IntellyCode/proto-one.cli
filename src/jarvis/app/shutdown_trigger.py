import asyncio
from collections.abc import Callable

from loguru import logger


class ShutdownTrigger:
    """A shutdown request from System 1's `shut_down` tool.

    `request` sets the request and logs it. `run(idle)` returns once the request is set and
    `idle` holds, checking `idle` every `poll_s` seconds.
    """

    def __init__(self, poll_s: float = 0.1):
        self._poll_s = poll_s
        self._requested = asyncio.Event()

    def request(self) -> None:
        """Sets the shutdown request."""
        logger.info("Shutdown requested by the mind")
        self._requested.set()

    async def run(self, idle: Callable[[], bool]) -> None:
        """Returns once the request is set and `idle` holds."""
        await self._requested.wait()
        while not idle():
            await asyncio.sleep(self._poll_s)
