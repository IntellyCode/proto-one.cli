from jarvis.contracts.events.event import Event
from jarvis.contracts.literals import TranscriptionSource


class TranscriptionChanged(Event):
    """A change of transcription mode.

    `on` is the mode and `source` its cause: the owner's key, System 1's tool, or an unmute,
    which ends the mode as Jarvis listens again.
    """

    on: bool
    source: TranscriptionSource
