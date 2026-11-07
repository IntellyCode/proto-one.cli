from typing import Literal

from jarvis.contracts.events.event import Event
from jarvis.contracts.literals import Activity, Gaze


class PresenceTransition(Event):
    """A debounced change in presence, identity, attention or activity."""

    present: bool
    identity: Literal["owner", "unknown"] | None
    attention: Gaze | None
    activity: Activity
    conf: float | None
