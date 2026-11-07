from jarvis.contracts.events.event import Event


class VadFrame(Event):
    """Voice-activity probability and level of one microphone block."""

    prob: float
    rms: float
    muted: bool
