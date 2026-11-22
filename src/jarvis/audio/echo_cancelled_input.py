import time
from collections import deque
from collections.abc import Callable
from typing import Any

import numpy as np
import sounddevice as sd

from jarvis.audio.echo_canceller import FRAME, RATE, EchoCanceller
from jarvis.audio.echo_dump import EchoDump
from jarvis.audio.echo_spans import EchoSpans
from jarvis.audio.playback_reference import PlaybackReference
from jarvis.audio.span_closing_stream import SpanClosingStream
from jarvis.audio.stamped_time import StampedTime


class EchoCancelledInput:
    """A microphone stream factory whose streams deliver the room with Jarvis's voice removed.

    This is the path for an input and an output on separate streams. Calling it with the
    arguments `MicStream` passes to `sounddevice.InputStream` opens a plain input stream through
    `stream_factory`. Its callback buffers the microphone into 10 ms frames and stamps each
    callback's first sample at the callback's `inputBufferAdcTime`, later samples by their offset
    from it, so the stamps sit on PortAudio's stream time and a lost buffer shifts only its own
    callback's samples. The canceller reads the samples Jarvis
    played at the stamped time from `reference`, which the output side writes at each block's
    `outputBufferDacTime`. The cleaned audio reaches the caller's callback in blocks of the
    caller's `blocksize`, each with a `StampedTime` carrying its first sample's wall-clock time
    (the stamp moved by `wall() - currentTime`) and the callback's `status`.

    `EchoSpans` groups the blocks into playback spans, one per reply with the gaps between
    clauses inside it. A span ends after 1.5 s of all-zero reference reads and when the stream
    stops; each ended span logs one INFO line (`EchoSpan.summary`) with the span's length, the
    microphone and cleaned levels, the decibels removed and the input overflows during the span.
    With a `dump`, the audio callback hands each ended span's block lists to it, and the joining
    and the write run on the dump's thread.
    """

    def __init__(
        self,
        reference: PlaybackReference,
        stream_factory: Callable[..., Any] = sd.InputStream,
        canceller: EchoCanceller | None = None,
        dump: EchoDump | None = None,
        wall: Callable[[], float] = time.time,
    ):
        self._reference = reference
        self._stream_factory = stream_factory
        self._canceller = canceller or EchoCanceller()
        self._dump = dump
        self._wall = wall

    def __call__(
        self,
        samplerate: int,
        blocksize: int,
        device: str | int | None,
        channels: int,
        dtype: str,
        callback: Callable[..., None],
    ) -> Any:
        """Opens a plain input stream that delivers echo-cancelled blocks to `callback`."""
        pending = np.zeros(0, np.float32)
        cleaned = np.zeros(0, np.float32)
        marks: deque[tuple[int, float]] = deque()
        received = 0
        processed = 0
        released = 0
        to_wall: float | None = None
        dropouts = 0
        spans = EchoSpans(self._dump)

        def stream_time(index: int) -> float:
            while len(marks) > 1 and marks[1][0] <= index:
                marks.popleft()
            start, adc = marks[0]
            return adc + (index - start) / RATE

        def hear(indata: np.ndarray, frames: int, time_info: Any, status: Any):
            nonlocal pending, cleaned, received, processed, released, to_wall, dropouts
            adc, current = _stream_times(time_info, frames)
            if to_wall is None:
                to_wall = self._wall() - current
            if getattr(status, "input_overflow", False):
                dropouts += 1
            marks.append((received, adc))
            received += len(indata)
            pending = np.concatenate((pending, indata[:, 0]))
            whole = len(pending) // FRAME * FRAME
            if whole:
                far = np.concatenate(
                    [
                        self._reference.read(stream_time(processed + k), FRAME)
                        for k in range(0, whole, FRAME)
                    ]
                )
                clean = self._canceller.process(pending[:whole], far)
                spans.add(pending[:whole], far, clean, dropouts)
                cleaned = np.concatenate((cleaned, clean))
                pending = pending[whole:]
                processed += whole
            while len(cleaned) >= blocksize:
                out = cleaned[:blocksize].reshape(-1, 1)
                cleaned = cleaned[blocksize:]
                block_time = StampedTime(stream_time(released) + to_wall)
                released += blocksize
                callback(out, blocksize, block_time, status)

        stream = self._stream_factory(
            samplerate=samplerate,
            blocksize=blocksize,
            device=device,
            channels=channels,
            dtype=dtype,
            callback=hear,
        )
        return SpanClosingStream(stream, lambda: spans.close(dropouts))


def _stream_times(time_info: Any, frames: int) -> tuple[float, float]:
    current = float(getattr(time_info, "currentTime", 0.0) or time.monotonic())
    adc = float(getattr(time_info, "inputBufferAdcTime", 0.0) or current - frames / RATE)
    return adc, current
