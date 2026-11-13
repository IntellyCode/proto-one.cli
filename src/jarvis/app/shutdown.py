import inspect
import time
from collections.abc import Awaitable, Callable
from typing import Any

from loguru import logger

from jarvis.app.status_publisher import StatusPublisher
from jarvis.bus import EventBus
from jarvis.contracts import SystemName, SystemStatus


class Shutdown:
    """Runs the registered close steps, the last registered first, and reports each one.

    Each step publishes `closing`, then `closed` with the time it took. A step that raises is
    logged and publishes `failed` with the error, and the next step runs. `systems` holds the
    latest status published for each system.
    """

    def __init__(self, bus: EventBus) -> None:
        self._status = StatusPublisher(bus)
        self._steps: list[tuple[SystemName, Callable[[], Awaitable[Any] | Any]]] = []

    @property
    def systems(self) -> dict[SystemName, SystemStatus]:
        """The latest status published for each system."""
        return self._status.systems

    def register(self, system: SystemName, step: Callable[[], Awaitable[Any] | Any]) -> None:
        """Adds the close step of `system`; it runs before every step registered earlier."""
        self._steps.append((system, step))

    async def run(self) -> None:
        """Runs every registered step once, the last registered first."""
        steps, self._steps = self._steps, []
        for system, step in reversed(steps):
            self._status.publish(system, "closing", None, None)
            started = time.monotonic()
            try:
                result = step()
                if inspect.isawaitable(result):
                    await result
            except Exception as error:
                logger.exception("{} close failed", system)
                self._status.publish(system, "failed", str(error), time.monotonic() - started)
                continue
            self._status.publish(system, "closed", None, time.monotonic() - started)
