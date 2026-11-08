from jarvis.contracts.events.event import Event
from jarvis.contracts.literals import ListenReason


class ListeningChanged(Event):
    """A change of the listening gate.

    `muted` is the gate and `reason` its cause: the idle deadline, the mute tool, the owner's M
    key or the owner's name.
    """

    muted: bool
    reason: ListenReason
