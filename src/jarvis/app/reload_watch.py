import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

from loguru import logger


class ReloadWatch:
    """Decides when a reload request proceeds.

    `run` waits for `requested`, then for `idle` to hold, then awaits `check`, which returns
    None when the new code imports and the error line otherwise. A passing check ends `run`
    once `idle` holds again.
    A failing check shows `Reload cancelled: <error>` through `show`, calls `clear` and waits for
    the next request.
    """

    def __init__(
        self,
        requested: Callable[[], Awaitable[Any]],
        idle: Callable[[], bool],
        check: Callable[[], Awaitable[str | None]],
        show: Callable[[str], None],
        clear: Callable[[], None],
        poll_s: float = 0.1,
    ) -> None:
        self._requested = requested
        self._idle = idle
        self._check = check
        self._show = show
        self._clear = clear
        self._poll_s = poll_s

    async def run(self) -> None:
        """Returns once a reload request passes its check."""
        while True:
            await self._requested()
            await self._wait_idle()
            error = await self._check()
            if error is None:
                await self._wait_idle()
                return
            logger.warning("Reload cancelled: {}", error)
            self._show(f"Reload cancelled: {error}")
            self._clear()

    async def _wait_idle(self) -> None:
        while not self._idle():
            await asyncio.sleep(self._poll_s)
