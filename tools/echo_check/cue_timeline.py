import threading
import time
from collections.abc import Callable, Sequence


class CueTimeline:
    """Runs cues at set times of a recording and waits out its duration.

    `run` calls each `(at_s, cue)` pair `at_s` seconds after the call starts, in time order, and
    returns when `duration_s` seconds have passed or `done` is set, whichever comes first.
    """

    def __init__(self, done: threading.Event):
        self._done = done

    def run(self, duration_s: float, cues: Sequence[tuple[float, Callable[[], None]]]) -> None:
        """Fires `cues` and waits until `duration_s` seconds after the call or until `done`."""
        start = time.monotonic()
        for at_s, cue in sorted(cues, key=lambda pair: pair[0]):
            if self._done.wait(timeout=max(0.0, start + at_s - time.monotonic())):
                return
            cue()
        self._done.wait(timeout=max(0.0, start + duration_s - time.monotonic()))
