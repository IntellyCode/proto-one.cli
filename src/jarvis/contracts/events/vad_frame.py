from typing import ClassVar

from jarvis.contracts.events.event import Event


class VadFrame(Event):
    """Voice-activity probability and level of one microphone block."""

    lossy: ClassVar[bool] = True

    prob: float
    rms: float
    muted: bool
