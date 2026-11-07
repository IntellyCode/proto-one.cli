from typing import Protocol

from jarvis.contracts.events.human_state import HumanState
from jarvis.contracts.records.face_frame import FaceFrame


class FaceSourcePort(Protocol):
    """Recent face frames and the latest aggregated human state."""

    def window(self, ms: int) -> list[FaceFrame]:
        """Returns the face frames of the last `ms` milliseconds, oldest first."""
        ...

    def latest_state(self) -> HumanState | None:
        """Returns the most recent human state, or None before the first one."""
        ...
