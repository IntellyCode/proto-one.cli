import threading
from collections.abc import Callable

import numpy as np

from jarvis.audio.echo_canceller import EchoCanceller

GAP_S = 1.5


class EchoReset:
    """The live `EchoCanceller` of the audio helper and one spare, renewed at a reply's start.

    `build` makes a canceller. The constructor builds the live canceller and one spare, and a daemon
    thread `echo-spare` builds the next spare after each swap, woken by an event, so the audio
    callback assigns a prebuilt canceller and builds none. `mark` sets the stale mark; the helper
    sets it at an audio slip. `canceller(played)` takes the reference block, the samples the
    speaker plays less any cue, in samples at `rate`, and returns the live canceller. It counts the
    run of zero playback in samples; a block that holds a non-zero sample after a zero run of at
    least `GAP_S` seconds, or as the first non-zero block, starts a reply. At a reply start with the
    mark set and a spare ready, the spare becomes the live canceller, the mark and the spare clear,
    the builder wakes and `on_swap` runs; a swap happens at most once per reply. A reply start with
    the mark set and no spare ready keeps the mark for the next reply. `wait_spare` blocks until a
    spare is ready.
    """

    def __init__(
        self, build: Callable[[], EchoCanceller], rate: int, on_swap: Callable[[], None]
    ) -> None:
        self._build = build
        self._on_swap = on_swap
        self._gap = round(GAP_S * rate)
        self._live = build()
        self._spare: EchoCanceller | None = build()
        self._silent = self._gap
        self._stale = False
        self._ready = threading.Event()
        self._ready.set()
        self._wanted = threading.Event()
        threading.Thread(target=self._refill, name="echo-spare", daemon=True).start()

    def mark(self) -> None:
        """Marks the live canceller stale."""
        self._stale = True

    def canceller(self, played: np.ndarray) -> EchoCanceller:
        """Returns the live canceller for the block `played`, swapping at a reply's start."""
        heard = np.flatnonzero(played)
        if not len(heard):
            self._silent += len(played)
            return self._live
        starts = self._silent >= self._gap
        self._silent = len(played) - 1 - int(heard[-1])
        spare = self._spare
        if starts and self._stale and spare is not None:
            self._live = spare
            self._stale = False
            self._spare = None
            self._ready.clear()
            self._wanted.set()
            self._on_swap()
        return self._live

    def wait_spare(self, timeout: float) -> bool:
        """Waits up to `timeout` seconds for a spare and returns whether one is ready."""
        return self._ready.wait(timeout)

    def _refill(self) -> None:
        while True:
            self._wanted.wait()
            self._wanted.clear()
            self._spare = self._build()
            self._ready.set()
