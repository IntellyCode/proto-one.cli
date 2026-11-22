import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

from loguru import logger


class ReloadTrigger:
    """A reload request from the keyboard or from System 1's `reload` tool.

    `request` records the turn that asked, sets the trigger's own event and logs the request.
    `requester_turn_id` is that turn, or None for a keyboard request. `wait` returns when the UI's
    request or the trigger's own event is set. `by_mind` is True from a `request` until `clear`,
    and False for a keyboard request. `clear` clears both events, ready for the next request.
    """

    def __init__(
        self, ui_wait: Callable[[], Awaitable[Any]], ui_clear: Callable[[], None]
    ) -> None:
        self._ui_wait = ui_wait
        self._ui_clear = ui_clear
        self._requested = asyncio.Event()
        self.requester_turn_id: str | None = None
        self.by_mind = False

    def request(self, turn_id: str | None) -> None:
        """Sets the trigger's own reload request, asked during the owner turn `turn_id`."""
        self.requester_turn_id = turn_id
        self.by_mind = True
        logger.info("Reload requested by the mind")
        self._requested.set()

    async def wait(self) -> None:
        """Returns when the UI's request or the trigger's own event is set."""
        ui = asyncio.create_task(self._ui_wait())
        mind = asyncio.create_task(self._requested.wait())
        try:
            await asyncio.wait({ui, mind}, return_when=asyncio.FIRST_COMPLETED)
        finally:
            ui.cancel()
            mind.cancel()
            await asyncio.gather(ui, mind, return_exceptions=True)

    def clear(self) -> None:
        """Clears the UI's request and the trigger's own."""
        self._ui_clear()
        self._requested.clear()
        self.requester_turn_id = None
        self.by_mind = False
