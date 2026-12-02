from collections.abc import Callable

import numpy as np
from loguru import logger

from jarvis.audio.echo_canceller import RATE
from jarvis.audio.echo_dump import EchoDump
from jarvis.audio.echo_health import EchoHealth
from jarvis.audio.echo_reset import GAP_S
from jarvis.audio.echo_span import EchoSpan


class EchoSpans:
    """Groups the blocks of a microphone stream into playback spans and reports each one.

    `add` takes one block of microphone samples, the reference read for it, the cleaned samples
    and the stream's running count of dropouts (input overflow and output underflow callbacks).
    A block whose reference holds non-zero samples opens a span or continues the open one.
    Blocks whose reference reads all zero wait; they join the span when playback resumes within
    `GAP_S` seconds, so a reply is one span with its clause gaps inside, and `GAP_S` seconds of
    them in a row end the span. `close` ends the open span. Ending a span logs
    `EchoSpan.summary` at DEBUG, hands the span's blocks to `EchoHealth` for its health line and
    to a `dump`, and calls `on_close`.
    """

    def __init__(
        self, dump: EchoDump | None, on_close: Callable[[], None] | None = None
    ) -> None:
        self._dump = dump
        self._on_close = on_close
        self._health = EchoHealth()
        self._span: EchoSpan | None = None
        self._waiting: list[tuple[np.ndarray, np.ndarray, np.ndarray]] = []
        self._first_dropouts = 0

    def add(
        self, near: np.ndarray, far: np.ndarray, cleaned: np.ndarray, dropouts: int
    ) -> None:
        """Adds one block."""
        if far.any():
            if self._span is None:
                self._span = EchoSpan()
                self._first_dropouts = dropouts
            for block in self._waiting:
                self._span.add(*block)
            self._waiting.clear()
            self._span.add(near, far, cleaned)
        elif self._span is not None:
            self._waiting.append((near, far, cleaned))
            if sum(len(block[0]) for block in self._waiting) >= GAP_S * RATE:
                self.close(dropouts)

    def close(self, dropouts: int) -> None:
        """Ends the open span, if any."""
        span, self._span = self._span, None
        self._waiting.clear()
        if span is None:
            return
        logger.debug(span.summary(dropouts - self._first_dropouts))
        self._health.report(span.blocks)
        if self._dump is not None:
            self._dump.write(span.blocks)
        if self._on_close is not None:
            self._on_close()
