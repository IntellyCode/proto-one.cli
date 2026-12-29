import json
import threading
import time
from collections.abc import Callable

from pydantic import BaseModel

from jarvis.machine.macos.transcription_badge import STATES


class BadgeSnapshot(BaseModel):
    """The badge's state, its latest level, and the time the state began."""

    state: str
    level: float
    since: float


class BadgeFeed:
    """The helper's view of the lines Jarvis writes: the current state and the latest level.

    `read(line)` takes one JSON line: `{"state": name}` with a name of `STATES` sets the state
    and its start time, `{"level": x}` sets the level, clamped to 0 to 1; anything else is
    ignored. A new `recording` resets the level. `snapshot()` returns the state for the drawing
    thread; reads and writes hold one lock.
    """

    def __init__(self, now: Callable[[], float] = time.monotonic):
        self._now = now
        self._lock = threading.Lock()
        self._state = "hidden"
        self._level = 0.0
        self._since = now()

    def read(self, line: str):
        """Applies one line from Jarvis."""
        try:
            message = json.loads(line)
        except ValueError:
            return
        if not isinstance(message, dict):
            return
        with self._lock:
            state = message.get("state")
            if state in STATES:
                self._state = state
                self._since = self._now()
                if state == "recording":
                    self._level = 0.0
            level = message.get("level")
            if isinstance(level, int | float):
                self._level = min(1.0, max(0.0, float(level)))

    def snapshot(self) -> BadgeSnapshot:
        """Returns the current state, level and state start time."""
        with self._lock:
            return BadgeSnapshot(state=self._state, level=self._level, since=self._since)
