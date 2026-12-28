from collections.abc import Callable

import numpy as np

from jarvis.audio.echo_canceller import RATE
from jarvis.audio.echo_dump import EchoDump
from jarvis.audio.echo_reset import GAP_S

Blocks = list[tuple[np.ndarray, np.ndarray, np.ndarray]]


class EchoSpans:
    """Groups the blocks of a microphone stream into playback spans and writes each to a dump.

    `add` takes one block of microphone samples, the reference read for it and the cleaned
    samples. A block whose reference holds non-zero samples opens a span or continues the open
    one. Blocks whose reference reads all zero wait; they join the span when playback resumes
    within `GAP_S` seconds, so a reply is one span with its clause gaps inside, and `GAP_S`
    seconds of them in a row end the span. `close` ends the open span. Ending a span hands its
    blocks to `dump`, if any, and calls `on_close`.
    """

    def __init__(self, dump: EchoDump | None, on_close: Callable[[], None] | None = None) -> None:
        self._dump = dump
        self._on_close = on_close
        self._span: Blocks | None = None
        self._waiting: Blocks = []

    def add(self, near: np.ndarray, far: np.ndarray, cleaned: np.ndarray) -> None:
        """Adds one block."""
        if far.any():
            if self._span is None:
                self._span = []
            self._span.extend(self._waiting)
            self._waiting.clear()
            self._span.append((near, far, cleaned))
        elif self._span is not None:
            self._waiting.append((near, far, cleaned))
            if sum(len(block[0]) for block in self._waiting) >= GAP_S * RATE:
                self.close()

    def close(self) -> None:
        """Ends the open span, if any."""
        span, self._span = self._span, None
        self._waiting.clear()
        if span is None:
            return
        if self._dump is not None:
            self._dump.write(span)
        if self._on_close is not None:
            self._on_close()
