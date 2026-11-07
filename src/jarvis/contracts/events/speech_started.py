from jarvis.contracts.events.event import Event


class SpeechStarted(Event):
    """The start of a user utterance."""

    utterance_id: str
    onset_ts: float
