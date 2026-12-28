import sys
import time

from loguru import logger

from jarvis.bus import EventBus
from jarvis.contracts import SystemName, SystemPhase, SystemStatus, SystemStatusChanged

GIGABYTE = 1024**3


def peak_resident_bytes() -> float | None:
    """Returns the process's peak resident memory in bytes, or None where `resource` is missing."""
    try:
        import resource
    except ImportError:
        return None
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss


class StatusPublisher:
    """Publishes each system's phase and keeps the latest status of every system.

    `publish` logs the time a phase took when it has one, and for a system that turns ready also
    the process's peak resident memory and, once MLX is loaded, its active memory; a figure the
    platform lacks is left out. It publishes `SystemStatusChanged` and stores the status
    in `systems`.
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
        if phase == "ready" and (memory := _memory()):
            logger.info("Memory after {}: {}", system, memory)
        status = SystemStatus(system=system, status=phase, detail=detail, took_s=took_s)
        self.systems[system] = status
        self._bus.publish(SystemStatusChanged(ts=time.time(), status=status))


def _memory() -> str:
    parts = []
    peak = peak_resident_bytes()
    if peak is not None:
        parts.append(f"peak resident {peak / GIGABYTE:.2f} GB")
    mx = sys.modules.get("mlx.core")
    if mx is not None:
        parts.append(f"MLX active {mx.get_active_memory() / GIGABYTE:.2f} GB")
    return ", ".join(parts)
