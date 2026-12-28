from collections.abc import Callable

from loguru import logger

from jarvis.bus import EventBus
from jarvis.contracts import TurnState, TurnStateChanged
from jarvis.contracts.literals import SPEAKING_STATES as SPEAKING

PAUSED = ("user_paused", "user_thinking")


class TurnStateMachine:
    """The current turn state and its transitions.

    Each change publishes `TurnStateChanged` and calls `on_speaking` when the new state is a
    speaking state. `unanswered` is true from a voice commit until its answer begins or the user
    takes the turn back; speech starting meanwhile resumes the committed turn.
    """

    def __init__(self, bus: EventBus, on_speaking: Callable[[], None]):
        self._bus = bus
        self._on_speaking = on_speaking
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
        if new in SPEAKING:
            self._on_speaking()
        self._bus.publish(TurnStateChanged(ts=now, old=old, new=new))
        logger.debug("Turn state {} -> {}", old, new)
