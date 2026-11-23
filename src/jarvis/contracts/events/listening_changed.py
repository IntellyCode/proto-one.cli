from jarvis.contracts.events.event import Event
from jarvis.contracts.literals import ListenReason


class ListeningChanged(Event):
    """A change of the listening gate.

    `muted` is the gate and `reason` its cause: the idle deadline, the mute tool, the owner's M
    key, the owner's name, the start of transcription mode, or a reload that resumes
    a muted run.
    """

    muted: bool
    reason: ListenReason
