import inspect
import time
from collections.abc import Awaitable, Callable
from typing import Any

from loguru import logger

from jarvis.bus import EventBus
from jarvis.contracts import SystemName, SystemPhase, SystemStatus, SystemStatusChanged


class Shutdown:
    """Runs the registered close steps, the last registered first, and reports each one.

    Each step publishes `closing`, then `closed` with the time it took. A step that raises is
    logged and publishes `failed` with the error, and the next step runs. `systems` holds the
    latest status published for each system.
    """

    def __init__(self, bus: EventBus):
        self._bus = bus
        self.systems: dict[SystemName, SystemStatus] = {}
        self._steps: list[tuple[SystemName, Callable[[], Awaitable[Any] | Any]]] = []

    def register(self, system: SystemName, step: Callable[[], Awaitable[Any] | Any]):
        """Adds the close step of `system`; it runs before every step registered earlier."""
        self._steps.append((system, step))

    async def run(self):
        """Runs every registered step once, the last registered first."""
        steps, self._steps = self._steps, []
        for system, step in reversed(steps):
            self._publish(system, "closing", None, None)
            started = time.monotonic()
            try:
                result = step()
                if inspect.isawaitable(result):
                    await result
            except Exception as error:
                logger.exception("{} close failed", system)
                self._publish(system, "failed", str(error), time.monotonic() - started)
                continue
            self._publish(system, "closed", None, time.monotonic() - started)

    def _publish(
        self, system: SystemName, phase: SystemPhase, detail: str | None, took_s: float | None
    ):
        if took_s is not None:
            logger.info("System {} {} in {:.2f} s", system, phase, took_s)
        status = SystemStatus(system=system, status=phase, detail=detail, took_s=took_s)
        self.systems[system] = status
        self._bus.publish(SystemStatusChanged(ts=time.time(), status=status))
