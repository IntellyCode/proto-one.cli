import time

from loguru import logger

from jarvis.bus import EventBus
from jarvis.contracts import SystemName, SystemPhase, SystemStatus, SystemStatusChanged


class StatusPublisher:
    """Publishes each system's phase and keeps the latest status of every system.

    `publish` logs the time a phase took when it has one, publishes `SystemStatusChanged` and
    stores the status in `systems`.
    """

    def __init__(self, bus: EventBus):
        self._bus = bus
        self.systems: dict[SystemName, SystemStatus] = {}

    def publish(
        self, system: SystemName, phase: SystemPhase, detail: str | None, took_s: float | None
    ) -> None:
        """Publishes `phase` for `system` and keeps it as the system's latest status."""
        if took_s is not None:
            logger.info("System {} {} in {:.2f} s", system, phase, took_s)
        status = SystemStatus(system=system, status=phase, detail=detail, took_s=took_s)
        self.systems[system] = status
        self._bus.publish(SystemStatusChanged(ts=time.time(), status=status))
