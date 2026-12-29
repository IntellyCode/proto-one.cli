import asyncio
import time
from collections.abc import Callable

from loguru import logger

from jarvis.app.status_publisher import peak_resident_bytes
from jarvis.bus import EventBus
from jarvis.contracts import (
    AgentChanged,
    ExchangeRecorded,
    SystemStatusChanged,
    TurnRecorded,
)
from jarvis.sdk import ClaudeGateway

MEGABYTE = 1024**2
MINUTES = 15
"""The minutes between the `Health:` lines of `jarvis.log`."""


class HealthBeat:
    """Logs one `Health:` line at INFO every `minutes` minutes from its own task.

    The line holds the seconds since the beat was made (`up`), the turns recorded (`turns`), the
    exchanges of System 1 that ended (`replies`), the agents running (`agents`), the peak resident
    memory in MB (`rss_mb`, left out where the platform offers no figure), the lag of the beat's
    own wake in ms (`loop_lag_ms`), the phases of
    the `microphone`, `mind` and voice systems (`audio`, `mind`, `voice`), and whether Claude usage
    is available (`usage`). `run` consumes the bus events that the counts read, so the counts hold
    from the moment the beat is made.
    """

    def __init__(
        self,
        bus: EventBus,
        gateway: ClaudeGateway,
        voice: str,
        minutes: int,
        now: Callable[[], float] = time.monotonic,
    ):
        self._gateway = gateway
        self._voice = voice
        self._seconds = minutes * 60.0
        self._now = now
        self._started = now()
        self._turns = 0
        self._replies = 0
        self._agents = 0
        self._phases: dict[str, str] = {}
        self._subscription = bus.subscribe(
            TurnRecorded, ExchangeRecorded, AgentChanged, SystemStatusChanged
        )

    async def run(self):
        """Logs a `Health:` line every interval until the task ends, then closes the bus feed."""
        counting = asyncio.create_task(self._count(), name="health_count")
        try:
            while True:
                due = self._now() + self._seconds
                await asyncio.sleep(self._seconds)
                lag_ms = (self._now() - due) * 1000
                peak = peak_resident_bytes()
                rss = "" if peak is None else f" rss_mb={peak / MEGABYTE:.0f}"
                logger.info(
                    "Health: up={:.0f} turns={} replies={} agents={}{} "
                    "loop_lag_ms={:.0f} audio={} mind={} voice={} usage={}",
                    self._now() - self._started,
                    self._turns,
                    self._replies,
                    self._agents,
                    rss,
                    lag_ms,
                    self._phases.get("microphone", "none"),
                    self._phases.get("mind", "none"),
                    self._phases.get(self._voice, "none"),
                    "available" if self._gateway.available else "paused",
                )
        finally:
            self._subscription.close()
            counting.cancel()

    async def _count(self):
        async for event in self._subscription:
            match event:
                case TurnRecorded():
                    self._turns += 1
                case ExchangeRecorded():
                    self._replies += 1
                case AgentChanged(running_count=count):
                    self._agents = count
                case SystemStatusChanged(status=status):
                    self._phases[status.system] = status.status
