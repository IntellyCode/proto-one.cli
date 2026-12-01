import threading
import time
from collections import deque
from collections.abc import Callable
from typing import Any

import numpy as np

from jarvis.audio.duplex_child import (
    ANOMALY_RECORD,
    CLOCKS,
    DAC,
    FRAME_RECORD,
    GAP,
    IN_LATENCY,
    INPUT_OVERFLOW,
    INPUT_UNDERFLOW,
    LATE,
    OUT_LATENCY,
    OVERRUN,
    PLAY_RATE,
    SWAP,
    UNDERFLOW,
)
from jarvis.audio.echo_canceller import FRAME, RATE
from jarvis.audio.echo_reset import EchoReset
from jarvis.audio.playback_reference import PlaybackReference
from jarvis.helpers.sample_ring import SampleRing


class TwoStreamChild:
    """The per-callback work of a separate output and input stream, run in the audio helper.

    This is the mode for devices that refuse one duplex stream. `play_callback` has the signature of
    a `sounddevice.OutputStream` callback at 24 kHz, one channel: it fills `outdata` from `play`,
    with zeros and a `GAP` anomaly where the ring is short, counts an output underflow as a dropout
    with an `UNDERFLOW` anomaly, records `LATE` and `DAC` anomalies as `DuplexChild` does, and
    writes the played block to a `PlaybackReference` at its `outputBufferDacTime`. `hear_callback`
    has the signature of a `sounddevice.InputStream` callback at 16 kHz, one channel: it counts a
    callback with input overflow or underflow as a dropout, places each callback's first sample at
    its `inputBufferAdcTime` and later samples by their offset from it, reads the reference at each
    10 ms frame's stamped stream time, runs the canceller that `echo` returns for the reference
    frames and writes one `FRAME_RECORD` per frame to `frames`, its stamp moved onto the wall clock
    by `wall() - currentTime` of the first input callback (`OVERRUN` when `frames` is full). The
    first callback of each stream notes its `currentTime` against `time.monotonic`; once both
    streams have, one `CLOCKS` anomaly carries the output clock minus the input clock in
    milliseconds. A `LATE` or `DAC` on the output side calls `echo.mark()` and writes an
    `OUT_LATENCY` anomaly with `(outputBufferDacTime - currentTime)`; an input flag calls
    `echo.mark()` and writes an `IN_LATENCY` anomaly with `(currentTime - inputBufferAdcTime)`, in
    milliseconds (NaN when a time is missing); each side writes its value at its first callback.
    `swapped` writes a `SWAP` anomaly; it is the `on_swap` of the `EchoReset`. Both callbacks call
    `tick` at their end, and a lock serialises their writes to `anomalies`.
    """

    def __init__(
        self,
        play: SampleRing,
        frames: SampleRing,
        anomalies: SampleRing,
        cue: SampleRing,
        echo: EchoReset,
        tick: Callable[[], None],
        wall: Callable[[], float] = time.time,
        clock: Callable[[], float] = time.perf_counter,
    ):
        self._play = play
        self._frames = frames
        self._anomalies = anomalies
        self._cue = cue
        self._echo = echo
        self._tick = tick
        self._wall = wall
        self._clock = clock
        self._reference = PlaybackReference()
        self._lock = threading.Lock()
        self._pending = np.zeros(0, np.float32)
        self._marks: deque[tuple[int, float]] = deque()
        self._received = 0
        self._processed = 0
        self._to_wall: float | None = None
        self._play_dropouts = 0
        self._hear_dropouts = 0
        self._last_call: float | None = None
        self._last_dac = 0.0
        self._clocks: dict[str, float] = {}
        self._record = np.zeros(1, FRAME_RECORD)
        self._note = np.zeros(1, ANOMALY_RECORD)

    def play_callback(self, outdata: np.ndarray, frames: int, time_info: Any, status: Any) -> None:
        """Handles one output callback."""
        self._note_clock("output", time_info)
        if self._last_call is None:
            self._out_latency(time_info)
        self._note_timing(frames, time_info)
        got = self._play.read_into(outdata[:, 0])
        if got < frames:
            outdata[got:] = 0
            self._anomaly(GAP, (frames - got) / PLAY_RATE * 1000)
        if getattr(status, "output_underflow", False):
            self._play_dropouts += 1
            self._anomaly(UNDERFLOW, 0.0)
        flags = np.zeros(frames, np.uint8)
        self._cue.read_into(flags)
        played = np.zeros(frames, np.float32) if flags.any() else outdata[:, 0].copy()
        self._reference.write(played, _dac_time(time_info))
        self._tick()

    def hear_callback(self, indata: np.ndarray, frames: int, time_info: Any, status: Any) -> None:
        """Handles one input callback."""
        self._note_clock("input", time_info)
        adc, current = _stream_times(time_info, frames)
        if self._to_wall is None:
            self._to_wall = self._wall() - current
            self._in_latency(time_info)
        flags = 0
        if getattr(status, "input_overflow", False):
            flags |= INPUT_OVERFLOW
        if getattr(status, "input_underflow", False):
            flags |= INPUT_UNDERFLOW
        if flags:
            self._hear_dropouts += 1
            self._echo.mark()
            self._in_latency(time_info)
        self._marks.append((self._received, adc))
        self._received += len(indata)
        self._pending = np.concatenate((self._pending, indata[:, 0].astype(np.float32)))
        whole = len(self._pending) // FRAME * FRAME
        if whole:
            times = [self._stream_time(self._processed + k) for k in range(0, whole, FRAME)]
            far = np.concatenate([self._reference.read(at, FRAME) for at in times])
            clean = self._echo.canceller(far).process(self._pending[:whole], far)
            for index, at in enumerate(times):
                self._write_frame(slice(index * FRAME, (index + 1) * FRAME), far, clean, at, flags)
            self._pending = self._pending[whole:]
            self._processed += whole
        self._tick()

    def _write_frame(
        self, span: slice, far: np.ndarray, clean: np.ndarray, at: float, flags: int
    ) -> None:
        record = self._record
        record["near"][0] = self._pending[span]
        record["far"][0] = far[span]
        record["cleaned"][0] = clean[span]
        record["stamp"][0] = at + self._to_wall
        record["dropouts"][0] = self._play_dropouts + self._hear_dropouts
        record["flags"][0] = flags
        if not self._frames.write(record):
            self._anomaly(OVERRUN, 0.0)

    def _stream_time(self, index: int) -> float:
        while len(self._marks) > 1 and self._marks[1][0] <= index:
            self._marks.popleft()
        start, adc = self._marks[0]
        return adc + (index - start) / RATE

    def swapped(self) -> None:
        """Records that the echo canceller was renewed."""
        self._anomaly(SWAP, 0.0)

    def _in_latency(self, time_info: Any) -> None:
        current = getattr(time_info, "currentTime", 0.0)
        adc = getattr(time_info, "inputBufferAdcTime", 0.0)
        self._anomaly(IN_LATENCY, (current - adc) * 1000 if current and adc else float("nan"))

    def _out_latency(self, time_info: Any) -> None:
        current = getattr(time_info, "currentTime", 0.0)
        dac = getattr(time_info, "outputBufferDacTime", 0.0)
        self._anomaly(OUT_LATENCY, (dac - current) * 1000 if current and dac else float("nan"))

    def _anomaly(self, kind: int, ms: float) -> None:
        with self._lock:
            self._note["kind"][0] = kind
            self._note["wall"][0] = self._wall()
            self._note["ms"][0] = ms
            self._anomalies.write(self._note)

    def _note_timing(self, frames: int, time_info: Any) -> None:
        now = self._clock()
        block = frames / PLAY_RATE
        last, self._last_call = self._last_call, now
        if last is not None and now - last > 2 * block:
            self._anomaly(LATE, (now - last) * 1000)
            self._echo.mark()
            self._out_latency(time_info)
        dac = getattr(time_info, "outputBufferDacTime", 0.0)
        previous, self._last_dac = self._last_dac, dac
        if dac and previous and abs(dac - previous - block) > block / 2:
            self._anomaly(DAC, (dac - previous) * 1000)
            self._echo.mark()
            self._out_latency(time_info)

    def _note_clock(self, side: str, time_info: Any) -> None:
        if side in self._clocks:
            return
        offset = float(getattr(time_info, "currentTime", 0.0)) - time.monotonic()
        with self._lock:
            self._clocks[side] = offset
            both = len(self._clocks) == 2
        if both:
            self._anomaly(CLOCKS, (self._clocks["output"] - self._clocks["input"]) * 1000)


def _dac_time(time_info: Any) -> float:
    dac = getattr(time_info, "outputBufferDacTime", 0.0)
    return float(dac or getattr(time_info, "currentTime", 0.0) or time.monotonic())


def _stream_times(time_info: Any, frames: int) -> tuple[float, float]:
    current = float(getattr(time_info, "currentTime", 0.0) or time.monotonic())
    adc = float(getattr(time_info, "inputBufferAdcTime", 0.0) or current - frames / RATE)
    return adc, current
