from jarvis.contracts.events.event import Event
from jarvis.contracts.literals import TurnState


class TurnStateChanged(Event):
    """A transition of the turn controller's state machine."""

    old: TurnState
    new: TurnState
