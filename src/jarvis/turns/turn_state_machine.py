from loguru import logger

from jarvis.bus import EventBus
from jarvis.contracts import TurnState, TurnStateChanged

PAUSED = ("user_paused", "user_thinking")


class TurnStateMachine:
    """The current turn state and its transitions.

    Each change publishes `TurnStateChanged`.
    """

    def __init__(self, bus: EventBus):
        self._bus = bus
        self._state: TurnState = "idle"

    @property
    def state(self) -> TurnState:
        """The current turn state."""
        return self._state

    def enter(self, new: TurnState, now: float):
        """Moves to `new` at `now`; does nothing when `new` is the current state."""
        if new == self._state:
            return
        old, self._state = self._state, new
        self._bus.publish(TurnStateChanged(ts=now, old=old, new=new))
        logger.debug("Turn state {} -> {}", old, new)
