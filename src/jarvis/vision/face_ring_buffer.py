import time
from collections import deque

from jarvis.contracts.records.face_frame import FaceFrame


class FaceRingBuffer:
    """The last 8 face frames, written by the vision thread and read from any thread."""

    def __init__(self) -> None:
        self._frames: deque[FaceFrame] = deque(maxlen=8)

    def push(self, frame: FaceFrame) -> None:
        """Appends `frame`, dropping the oldest once 8 are held."""
        self._frames.append(frame)

    def window(self, ms: int) -> list[FaceFrame]:
        """Returns the held frames stamped within the last `ms` milliseconds, oldest first."""
        start = time.time() - ms / 1000
        return [frame for frame in tuple(self._frames) if frame.ts >= start]
