from loguru import logger

from jarvis.bus import EventBus
from jarvis.contracts import ReadingPaused


class ReadingSwitch:
    """Whether the heartbeat's own reading is paused, for the run.

    `set(paused, now)` sets the state, publishes `ReadingPaused` and logs it; it returns whether
    the state changed. The state starts unpaused.
    """

    def __init__(self, bus: EventBus):
        self._bus = bus
        self.paused = False

    def set(self, paused: bool, now: float) -> bool:
        """Sets the state to `paused` and publishes the change; returns whether it changed."""
        if paused == self.paused:
            return False
        self.paused = paused
        logger.info("Reading paused: {}", paused)
        self._bus.publish(ReadingPaused(ts=now, paused=paused))
        return True
