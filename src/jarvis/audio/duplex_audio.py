import gc
import threading
import time
from collections import deque
from collections.abc import Callable
from typing import Any

import numpy as np
import sounddevice as sd
import soxr
from loguru import logger

from jarvis.audio.duplex_handle import DuplexHandle
from jarvis.audio.echo_cancelled_input import EchoCancelledInput
from jarvis.audio.echo_canceller import FRAME, RATE, EchoCanceller
from jarvis.audio.echo_dump import EchoDump
from jarvis.audio.echo_spans import EchoSpans
from jarvis.audio.playback_reference import PlaybackReference
from jarvis.audio.stamped_time import StampedTime

PLAY_RATE = 24_000
MIC_BLOCK = 512
GC_PAUSE_S = 0.005
ANOMALIES = 512


class DuplexAudio:
    """Jarvis's speaker and microphone on one duplex stream, with Jarvis's voice removed.

    `output_stream` and `input_stream` take the keyword arguments the player and `MicStream` pass
    to `sounddevice.OutputStream` and `sounddevice.InputStream` and return `DuplexHandle`s. The
    first handle to start opens one `sounddevice.Stream` at 24 kHz, one channel each way, on
    `(input_device, output_device)` with `blocksize` frames per callback; the stream closes when
    every handle has closed. Each callback fills the output with the player's callback (silence
    without one), resamples the played block and the microphone block to 16 kHz with two
    identical `soxr` streams, runs the `EchoCanceller` on whole 10 ms frames, and hands the
    cleaned audio to the microphone callback in its blocksize. Each delivered block carries a
    `StampedTime` with the wall-clock time of its first sample: the callback's
    `inputBufferAdcTime` moved onto the wall clock by `wall() - currentTime`, advanced by the
    samples after the callback's first one; the 16 kHz sample index of each callback's first
    sample adds the resampler's held-back samples (`delay()`). The canceller runs on every
    callback, so it stays adapted while the microphone is closed; cleaned audio without a
    microphone callback is dropped. Input overflow, input underflow and output underflow
    callbacks count as dropouts (an output underflow logs a WARNING as a speaker underflow, and
    the microphone callback receives the input flags only), and `EchoSpans` reports them with
    each playback span.

    When the duplex stream cannot open, one WARNING names the devices and each side opens its own
    stream: the output through `output_factory`, with every played block written to a
    `PlaybackReference` at its `outputBufferDacTime`, and the input through
    `EchoCancelledInput` over `input_factory`, which reads that reference at each block's
    `inputBufferAdcTime`. The separate streams log once at INFO how far the two streams' clocks
    differ.

    The callback records timing anomalies in a bounded buffer of `(kind, wall time, milliseconds,
    generation)` tuples: `dac` when `outputBufferDacTime` advances by more than half a block away
    from the block's duration, `late` when the wall-clock interval since the previous callback
    exceeds two block durations, and `gc` (with the generation) for each garbage collection
    longer than 5 ms while the duplex stream is open. `EchoSpans` calls `_flush_timing` at the end
    of each playback span and the close of the stream; it logs one WARNING with a count, the max
    and the values of each kind, and nothing when the buffer is empty. `stream_latency` is the
    `latency` argument of the duplex `sounddevice.Stream` (`"low"`, `"high"` or seconds); `None`
    leaves PortAudio's default.
    """

    def __init__(
        self,
        input_device: str | int | None,
        output_device: str | int | None,
        blocksize: int,
        canceller: EchoCanceller,
        dump: EchoDump | None = None,
        stream_factory: Callable[..., Any] = sd.Stream,
        output_factory: Callable[..., Any] = sd.OutputStream,
        input_factory: Callable[..., Any] = sd.InputStream,
        wall: Callable[[], float] = time.time,
        clock: Callable[[], float] = time.perf_counter,
        stream_latency: str | float | None = None,
    ):
        self._devices = (input_device, output_device)
        self._blocksize = blocksize
        self._canceller = canceller
        self._dump = dump
        self._stream_factory = stream_factory
        self._output_factory = output_factory
        self._input_factory = input_factory
        self._wall = wall
        self._clock = clock
        self._stream_latency = stream_latency
        self._anomalies: deque[tuple[str, float, float, int]] = deque(maxlen=ANOMALIES)
        self._last_call: float | None = None
        self._last_dac = 0.0
        self._gc_start = 0.0
        self._lock = threading.Lock()
        self._handles = 0
        self._stream: Any = None
        self._separate = False
        self._play: Callable[..., None] | None = None
        self._hear: tuple[Callable[..., None], int] | None = None
        self._sides: dict[str, Any] = {}
        self._requests: dict[str, dict[str, Any]] = {}
        self._near: soxr.ResampleStream | None = soxr.ResampleStream(
            PLAY_RATE, RATE, 1, dtype="float32"
        )
        self._far: soxr.ResampleStream | None = soxr.ResampleStream(
            PLAY_RATE, RATE, 1, dtype="float32"
        )
        self._pending_near = np.zeros(0, np.float32)
        self._pending_far = np.zeros(0, np.float32)
        self._cleaned = np.zeros(0, np.float32)
        self._markers: deque[tuple[int, float]] = deque()
        self._resampled = 0
        self._released = 0
        self._dropouts = 0
        self._spans = EchoSpans(dump, self._flush_timing)
        self._reference = PlaybackReference()
        self._clocks: dict[str, float] = {}

    def output_stream(self, **kwargs: Any) -> DuplexHandle:
        """Returns the speaker's handle; its `start` registers the player's callback."""
        return self._handle("output", kwargs)

    def input_stream(self, **kwargs: Any) -> DuplexHandle:
        """Returns the microphone's handle; its `start` registers the microphone callback."""
        return self._handle("input", kwargs)

    def _handle(self, side: str, kwargs: dict[str, Any]) -> DuplexHandle:
        with self._lock:
            self._handles += 1
        return DuplexHandle(
            lambda: self._start(side, kwargs),
            lambda: self._stop(side),
            self._release,
        )

    def _start(self, side: str, kwargs: dict[str, Any]) -> None:
        if side == "output":
            self._play = kwargs["callback"]
        else:
            self._hear = (kwargs["callback"], kwargs.get("blocksize", MIC_BLOCK))
        self._requests[side] = kwargs
        if self._stream is None and not self._separate:
            self._open_duplex()
        if self._separate:
            self._open_side(side)

    def _stop(self, side: str) -> None:
        if side == "output":
            self._play = None
        else:
            self._hear = None
        stream = self._sides.pop(side, None)
        if stream is not None:
            try:
                stream.stop()
            finally:
                stream.close()

    def _release(self) -> None:
        with self._lock:
            self._handles -= 1
            last = self._handles == 0
        if last and self._stream is not None:
            stream, self._stream = self._stream, None
            if self._gc_hook in gc.callbacks:
                gc.callbacks.remove(self._gc_hook)
            try:
                stream.stop()
            finally:
                stream.close()
                self._spans.close(self._dropouts)
                self._flush_timing()
                self._near = self._far = None

    def _open_duplex(self) -> None:
        self._near = soxr.ResampleStream(PLAY_RATE, RATE, 1, dtype="float32")
        self._far = soxr.ResampleStream(PLAY_RATE, RATE, 1, dtype="float32")
        options: dict[str, Any] = {}
        if self._stream_latency is not None:
            options["latency"] = self._stream_latency
        try:
            stream = self._stream_factory(
                samplerate=PLAY_RATE,
                blocksize=self._blocksize,
                device=self._devices,
                channels=(1, 1),
                dtype="float32",
                callback=self._callback,
                **options,
            )
        except sd.PortAudioError as error:
            self._fall_back(error)
            return
        try:
            stream.start()
        except sd.PortAudioError as error:
            stream.close()
            self._fall_back(error)
            return
        self._stream = stream
        self._last_call = None
        self._last_dac = 0.0
        gc.callbacks.append(self._gc_hook)

    def _gc_hook(self, phase: str, info: dict[str, int]) -> None:
        if phase == "start":
            self._gc_start = self._clock()
            return
        pause = self._clock() - self._gc_start
        if pause > GC_PAUSE_S:
            self._anomalies.append(("gc", self._wall(), pause * 1000, info["generation"]))

    def _flush_timing(self) -> None:
        found: dict[str, list[float]] = {"dac": [], "late": [], "gc": []}
        generations: list[int] = []
        while self._anomalies:
            kind, _, ms, generation = self._anomalies.popleft()
            found[kind].append(ms)
            if kind == "gc":
                generations.append(generation)
        parts = []
        for kind, label in (("dac", "DAC steps"), ("late", "late callbacks"), ("gc", "GC pauses")):
            values = found[kind]
            if not values:
                continue
            detail = f"max {max(values):.1f} ms"
            if kind == "gc":
                detail += f", gen {generations[values.index(max(values))]}"
            listed = ", ".join(f"{value:.1f}" for value in values)
            parts.append(f"{len(values)} {label} ({detail}; ms: {listed})")
        if parts:
            logger.warning("audio timing: {}", ", ".join(parts))

    def _fall_back(self, error: Exception) -> None:
        logger.warning(
            "Duplex audio on input {} and output {} failed ({}); opening separate streams",
            *self._devices,
            error,
        )
        self._separate = True
        for side in self._requests:
            if side not in self._sides:
                self._open_side(side)

    def _open_side(self, side: str) -> None:
        if side in self._sides:
            return
        kwargs = dict(self._requests[side])
        if side == "output":
            kwargs["callback"] = self._play_separately
            stream = self._output_factory(**kwargs)
        else:
            factory = EchoCancelledInput(
                self._reference, self._timed_input, self._canceller, self._dump
            )
            stream = factory(**kwargs)
        self._sides[side] = stream
        stream.start()

    def _timed_input(self, **kwargs: Any) -> Any:
        hear = kwargs["callback"]

        def timed(indata: np.ndarray, frames: int, time_info: Any, status: Any):
            self._note_clock("input", time_info)
            hear(indata, frames, time_info, status)

        kwargs["callback"] = timed
        return self._input_factory(**kwargs)

    def _play_separately(self, outdata: np.ndarray, frames: int, time_info: Any, status: Any):
        play = self._play
        if play is None:
            outdata.fill(0)
        else:
            play(outdata, frames, time_info, status)
        self._note_clock("output", time_info)
        self._reference.write(outdata[:, 0].copy(), _dac_time(time_info))

    def _note_clock(self, side: str, time_info: Any) -> None:
        if side in self._clocks or len(self._clocks) == 2:
            return
        self._clocks[side] = float(getattr(time_info, "currentTime", 0.0)) - time.monotonic()
        if len(self._clocks) == 2:
            gap = (self._clocks["output"] - self._clocks["input"]) * 1000
            logger.info("Separate audio streams: their clocks differ by {:.1f} ms", gap)

    def _callback(
        self,
        indata: np.ndarray,
        outdata: np.ndarray,
        frames: int,
        time_info: Any,
        status: Any,
    ):
        self._note_timing(frames, time_info)
        play = self._play
        if play is None:
            outdata.fill(0)
        else:
            play(outdata, frames, time_info, status)
        if getattr(status, "input_overflow", False) or getattr(status, "input_underflow", False):
            self._dropouts += 1
        if getattr(status, "output_underflow", False):
            self._dropouts += 1
            logger.warning("Speaker underflow")
        first = self._resampled + round(self._near.delay())
        near16 = self._near.resample_chunk(indata[:, 0].astype(np.float32))
        far16 = self._far.resample_chunk(outdata[:, 0].copy())
        self._markers.append((first, _adc_wall(time_info, frames, self._wall())))
        self._resampled += len(near16)
        self._pending_near = np.concatenate((self._pending_near, near16))
        self._pending_far = np.concatenate((self._pending_far, far16))
        whole = min(len(self._pending_near), len(self._pending_far)) // FRAME * FRAME
        if whole:
            near = self._pending_near[:whole]
            far = self._pending_far[:whole]
            clean = self._canceller.process(near, far)
            self._spans.add(near, far, clean, self._dropouts)
            self._cleaned = np.concatenate((self._cleaned, clean))
            self._pending_near = self._pending_near[whole:]
            self._pending_far = self._pending_far[whole:]
        self._deliver(status)

    def _note_timing(self, frames: int, time_info: Any) -> None:
        now = self._clock()
        block = frames / PLAY_RATE
        last, self._last_call = self._last_call, now
        if last is not None and now - last > 2 * block:
            self._anomalies.append(("late", self._wall(), (now - last) * 1000, 0))
        dac = getattr(time_info, "outputBufferDacTime", 0.0)
        previous, self._last_dac = self._last_dac, dac
        if dac and previous and abs(dac - previous - block) > block / 2:
            self._anomalies.append(("dac", self._wall(), (dac - previous) * 1000, 0))

    def _deliver(self, status: Any) -> None:
        hear = self._hear
        size = MIC_BLOCK if hear is None else hear[1]
        while len(self._cleaned) >= size:
            block = self._cleaned[:size].reshape(-1, 1)
            self._cleaned = self._cleaned[size:]
            ts = self._stamp(self._released)
            self._released += size
            if hear is not None:
                hear[0](block, size, StampedTime(ts), _input_status(status))

    def _stamp(self, index: int) -> float:
        while len(self._markers) > 1 and self._markers[1][0] <= index:
            self._markers.popleft()
        start, wall = self._markers[0]
        return wall + (index - start) / RATE


def _input_status(status: Any) -> sd.CallbackFlags:
    flags = sd.CallbackFlags()
    flags.input_overflow = bool(getattr(status, "input_overflow", False))
    flags.input_underflow = bool(getattr(status, "input_underflow", False))
    return flags


def _adc_wall(time_info: Any, frames: int, wall: float) -> float:
    adc = getattr(time_info, "inputBufferAdcTime", 0.0)
    current = getattr(time_info, "currentTime", 0.0)
    if not adc or not current:
        return wall - frames / PLAY_RATE
    return wall - (current - adc)


def _dac_time(time_info: Any) -> float:
    dac = getattr(time_info, "outputBufferDacTime", 0.0)
    return float(dac or getattr(time_info, "currentTime", 0.0) or time.monotonic())
