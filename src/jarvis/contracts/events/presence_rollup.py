from jarvis.contracts.events.event import Event
from jarvis.contracts.literals import Activity


class PresenceRollup(Event):
    """Presence and affect summarised over one window starting at `window_start`."""

    window_start: float
    present_fraction: float | None
    dominant_activity: Activity | None
    mean_valence: float | None
    mean_arousal: float | None
    n_frames_with_face: int | None
