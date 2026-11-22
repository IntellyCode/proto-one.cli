from typing import Literal

from jarvis.contracts.events.event import Event


class StopRequested(Event):
    """A user request to stop the current speech, from the input line's key or a global key."""

    source: Literal["key", "hotkey"]
