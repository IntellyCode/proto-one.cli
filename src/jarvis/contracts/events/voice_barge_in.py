from jarvis.contracts.events.event import Event


class VoiceBargeIn(Event):
    """A voice that stops Jarvis: speech heard over his playback that passed the foreground gate.

    `ts` is when the gate admitted it, `utterance_id` the utterance the speech opened and
    `onset_ts` its speech onset.
    """

    utterance_id: str
    onset_ts: float
