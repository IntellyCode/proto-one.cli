from loguru import logger

from jarvis.bus import EventBus
from jarvis.contracts import TurnState, TurnStateChanged

PAUSED = ("user_paused", "user_thinking")


class TurnStateMachine:
    """The current turn state and its transitions.

    Each change publishes `TurnStateChanged`. `unanswered` is true from a voice commit until its
    answer begins or the user takes the turn back; speech starting meanwhile resumes the committed
    turn.
    """

    def __init__(self, bus: EventBus):
        self._bus = bus
        self._state: TurnState = "idle"
        self.unanswered = False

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
