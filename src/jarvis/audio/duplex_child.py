import time
from collections import deque
from collections.abc import Callable
from typing import Any

import numpy as np
import soxr

from jarvis.audio.echo_canceller import FRAME, RATE
from jarvis.audio.echo_reset import EchoReset
from jarvis.helpers.sample_ring import SampleRing

PLAY_RATE = 24_000
FRAME_RECORD = np.dtype(
    [
        ("near", np.float32, FRAME),
        ("far", np.float32, FRAME),
        ("cleaned", np.float32, FRAME),
        ("stamp", np.float64),
        ("dropouts", np.int32),
        ("flags", np.uint8),
    ]
)
ANOMALY_RECORD = np.dtype([("kind", np.uint8), ("wall", np.float64), ("ms", np.float32)])
DAC, LATE, GAP, UNDERFLOW, OVERRUN, CLOCKS = 1, 2, 3, 4, 5, 6
SWAP, IN_LATENCY, OUT_LATENCY = 7, 8, 9
INPUT_OVERFLOW, INPUT_UNDERFLOW = 1, 2


class DuplexChild:
    """The per-callback work of the duplex stream, run in the audio helper.

    `cue` is a ring of the float32 cue samples mixed into each played sample; the reference is the
    played block less those samples, so a block with only a cue gives a zero reference and speech
    keeps its reference. `callback` has the signature of a `sounddevice.Stream` callback at 24 kHz,
    one channel each way. It fills `outdata` from `play`, with zeros where the ring is short,
    resamples the microphone block and the reference block to 16 kHz with two identical `soxr`
    streams, runs the canceller that `echo` returns for the reference block on whole 10 ms frames
    and writes one `FRAME_RECORD` per frame to
    `frames`: the microphone, the reference, the cleaned samples, the wall-clock time of the frame's
    first sample (the callback's `inputBufferAdcTime` moved onto the wall clock by `wall() -
    currentTime`, with the resampler's held-back samples added to the sample index), the running
    dropout count and the input flags. Input overflow, input underflow and output underflow count as
    dropouts. `anomalies` receives `ANOMALY_RECORD`s: `LATE` when the interval since the previous
    callback exceeds two block durations (by `clock`), `DAC` when `outputBufferDacTime` advances by
    more than half a block away from the block's duration, `GAP` with the milliseconds of zeros
    played for a short ring, `UNDERFLOW` for an output underflow and `OVERRUN` for a frame dropped
    because `frames` is full; `CLOCKS` carries the milliseconds between the clocks of two separate
    streams and comes from `TwoStreamChild`. An input flag, a `LATE` and a `DAC` each call
    `echo.mark()` and write an `IN_LATENCY` anomaly with `(currentTime - inputBufferAdcTime)` and an
    `OUT_LATENCY` anomaly with `(outputBufferDacTime - currentTime)`, in milliseconds (NaN when a
    time is missing); the first callback writes the pair too. `swapped` writes a `SWAP` anomaly; it
    is the `on_swap` of the `EchoReset`. `tick` (the helper channel's `wake`) runs at the end of
    every callback.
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
        self._near = soxr.ResampleStream(PLAY_RATE, RATE, 1, dtype="float32")
        self._far = soxr.ResampleStream(PLAY_RATE, RATE, 1, dtype="float32")
        self._pending_near = np.zeros(0, np.float32)
        self._pending_far = np.zeros(0, np.float32)
        self._markers: deque[tuple[int, float]] = deque()
        self._resampled = 0
        self._emitted = 0
        self._dropouts = 0
        self._last_call: float | None = None
        self._last_dac = 0.0
        self._record = np.zeros(1, FRAME_RECORD)
        self._note = np.zeros(1, ANOMALY_RECORD)

    def callback(
        self,
        indata: np.ndarray,
        outdata: np.ndarray,
        frames: int,
        time_info: Any,
        status: Any,
    ) -> None:
        """Handles one duplex callback."""
        if self._last_call is None:
            self._latency(time_info)
        self._note_timing(frames, time_info)
        got = self._play.read_into(outdata[:, 0])
        if got < frames:
            outdata[got:] = 0
            self._anomaly(GAP, (frames - got) / PLAY_RATE * 1000)
        flags = 0
        if getattr(status, "input_overflow", False):
            flags |= INPUT_OVERFLOW
        if getattr(status, "input_underflow", False):
            flags |= INPUT_UNDERFLOW
        if flags:
            self._dropouts += 1
            self._slipped(time_info)
        if getattr(status, "output_underflow", False):
            self._dropouts += 1
            self._anomaly(UNDERFLOW, 0.0)
        first = self._resampled + round(self._near.delay())
        near16 = self._near.resample_chunk(indata[:, 0].astype(np.float32))
        reference = outdata[:, 0] - self._cue_block(frames)
        far16 = self._far.resample_chunk(reference)
        self._markers.append((first, _adc_wall(time_info, frames, self._wall())))
        self._resampled += len(near16)
        self._pending_near = np.concatenate((self._pending_near, near16))
        self._pending_far = np.concatenate((self._pending_far, far16))
        whole = min(len(self._pending_near), len(self._pending_far)) // FRAME * FRAME
        if whole:
            canceller = self._echo.canceller(reference)
            clean = canceller.process(self._pending_near[:whole], self._pending_far[:whole])
            for start in range(0, whole, FRAME):
                self._write_frame(start, clean, flags)
            self._pending_near = self._pending_near[whole:]
            self._pending_far = self._pending_far[whole:]
        self._tick()

    def _cue_block(self, frames: int) -> np.ndarray:
        cue = np.zeros(frames, np.float32)
        self._cue.read_into(cue)
        return cue

    def _write_frame(self, start: int, clean: np.ndarray, flags: int) -> None:
        span = slice(start, start + FRAME)
        record = self._record
        record["near"][0] = self._pending_near[span]
        record["far"][0] = self._pending_far[span]
        record["cleaned"][0] = clean[span]
        record["stamp"][0] = self._stamp(self._emitted)
        record["dropouts"][0] = self._dropouts
        record["flags"][0] = flags
        self._emitted += FRAME
        if not self._frames.write(record):
            self._anomaly(OVERRUN, 0.0)

    def swapped(self) -> None:
        """Records that the echo canceller was renewed."""
        self._anomaly(SWAP, 0.0)

    def _slipped(self, time_info: Any) -> None:
        self._echo.mark()
        self._latency(time_info)

    def _latency(self, time_info: Any) -> None:
        current = getattr(time_info, "currentTime", 0.0)
        adc = getattr(time_info, "inputBufferAdcTime", 0.0)
        dac = getattr(time_info, "outputBufferDacTime", 0.0)
        self._anomaly(IN_LATENCY, (current - adc) * 1000 if current and adc else float("nan"))
        self._anomaly(OUT_LATENCY, (dac - current) * 1000 if current and dac else float("nan"))

    def _anomaly(self, kind: int, ms: float) -> None:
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
            self._slipped(time_info)
        dac = getattr(time_info, "outputBufferDacTime", 0.0)
        previous, self._last_dac = self._last_dac, dac
        if dac and previous and abs(dac - previous - block) > block / 2:
            self._anomaly(DAC, (dac - previous) * 1000)
            self._slipped(time_info)

    def _stamp(self, index: int) -> float:
        while len(self._markers) > 1 and self._markers[1][0] <= index:
            self._markers.popleft()
        start, wall = self._markers[0]
        return wall + (index - start) / RATE


def _adc_wall(time_info: Any, frames: int, wall: float) -> float:
    adc = getattr(time_info, "inputBufferAdcTime", 0.0)
    current = getattr(time_info, "currentTime", 0.0)
    if not adc or not current:
        return wall - frames / PLAY_RATE
    return wall - (current - adc)
