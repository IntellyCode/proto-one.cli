from jarvis.contracts.events.event import Event


class SpeechStopped(Event):
    """The end of voice activity in a user utterance."""

    utterance_id: str
    offset_ts: float
