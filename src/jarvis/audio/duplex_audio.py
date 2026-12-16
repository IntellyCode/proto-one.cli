import gc
import threading
import time
from collections import deque
from collections.abc import Callable
from types import SimpleNamespace
from typing import Any

import numpy as np
import sounddevice as sd
from loguru import logger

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
from jarvis.audio.duplex_handle import DuplexHandle
from jarvis.audio.echo_canceller import FRAME, RATE
from jarvis.audio.echo_dump import EchoDump
from jarvis.audio.echo_spans import EchoSpans
from jarvis.audio.stamped_time import StampedTime
from jarvis.helpers import Helper
from jarvis.helpers.helper_error import HelperError
from jarvis.helpers.sample_ring import SampleRing

MIC_BLOCK = 512
GC_PAUSE_S = 0.005
LATENCY_LOG_S = 1.0
ANOMALIES = 512
LEAD_S = 0.1
PLAY_RING = PLAY_RATE
FRAME_RING = 512
ANOMALY_RING = 256
KINDS = {DAC: "dac", LATE: "late", GAP: "gap", OVERRUN: "overrun"}


class DuplexAudio:
    """Jarvis's speaker and microphone, run by the audio helper.

    `output_stream` and `input_stream` take the keyword arguments the player and `MicStream` pass
    to `sounddevice.OutputStream` and `sounddevice.InputStream` and return `DuplexHandle`s. The
    first handle to start runs the audio helper (`Helper` on `jarvis.audio.audio_helper`), which
    owns the devices `(input_device, output_device)`:
    one duplex `sounddevice.Stream` at 24 kHz, one channel each way, with `blocksize` frames per
    callback (`DuplexChild`), or, when the devices refuse a shared stream, an output stream at
    24 kHz and an input stream at 16 kHz aligned through a `PlaybackReference` by PortAudio's
    timestamps (`TwoStreamChild`). The helper ends when every handle has closed; a `HelperError`
    at its start reaches the handle's caller. Three `SampleRing`s in shared memory, owned by this
    process, cross the process boundary: the played samples (this process to the helper), the
    helper's 10 ms frame records of microphone, reference, cleaned audio, stamp, dropouts and
    input flags, and its timing anomalies. The helper wakes this process after each callback,
    and the helper's reader thread (`_pump`) drains the frame and anomaly rings, feeds
    `EchoSpans`, hands the cleaned audio to the microphone callback in its blocksize with a
    `StampedTime` carrying the wall-clock time of each block's first sample, and runs the
    player's callback (silence without one) until the play ring holds the lead of samples the
    speaker has not yet played: `LEAD_S` seconds, or two blocks when that is longer. The player's
    callback therefore runs up to the lead before the speaker plays its samples, and the helper
    references the samples it actually played. `echo_cancel` switches the helper's AEC3 on;
    `noise_suppression` switches its noise suppression on. The canceller runs on every callback,
    so it stays adapted while the microphone is closed; cleaned audio without a microphone
    callback is dropped. Input overflow, input underflow and output underflow callbacks count as
    dropouts (an output underflow logs a WARNING as a speaker underflow, and the microphone
    callback receives the input flags only), and `EchoSpans` reports them with each playback
    span.

    Each ready of the helper logs its mode: INFO naming the devices for the duplex stream, one
    WARNING naming the devices and the duplex error for separate streams, which then log at INFO
    how far their clocks differ. A crash of the helper restarts it on the same rings: the new
    helper continues at the rings' positions, so at most the samples in flight are lost,
    playback resumes from the ring and the canceller re-adapts; dropouts count on across runs.
    The third crash within a minute leaves the helper stopped and calls `on_failed(text)`.

    The helper's `SWAP` anomaly (its canceller renewed at the first reply after an audio slip)
    logs DEBUG. Its `IN_LATENCY` and `OUT_LATENCY` anomalies (the stream's input and output
    latency in milliseconds, NaN for an unknown side) update the latest pair, and one DEBUG line
    `Audio latency: input {a} ms, output {b} ms` logs per pump when none logged in the last
    `LATENCY_LOG_S` seconds (an unknown side prints `?`).

    A fourth ring, `cue`, carries the float32 cue samples the player's callback mixes into each
    played sample (`time_info.cue`, zeros for a block without a cue); the helper's canceller
    receives the played samples less the cue as its reference.

    The helper records timing anomalies in a ring and this class keeps them in a bounded buffer
    of `(kind, wall time, milliseconds, generation)` tuples: `dac` when `outputBufferDacTime`
    advances by more than half a block away from the block's duration, `late` when the interval
    since the previous callback exceeds two block durations, `gap` when the play ring is short
    and the speaker plays zeros, `overrun` when the frame ring is full and a microphone frame
    is lost, and `gc` (with the generation) for each garbage collection in this process longer
    than 5 ms while the helper runs. `EchoSpans` calls `_flush_timing` at the end of each
    playback span and at the close; it logs one WARNING with a count, the max and the values of
    each kind, and nothing when the buffer is empty. `stream_latency` is the `latency` argument
    of the duplex `sounddevice.Stream` (`"low"`, `"high"` or seconds); `None` leaves PortAudio's
    default.
    """

    def __init__(
        self,
        input_device: str | int | None,
        output_device: str | int | None,
        blocksize: int,
        echo_cancel: bool,
        noise_suppression: bool,
        on_failed: Callable[[str], None],
        dump: EchoDump | None = None,
        helper_factory: Callable[..., Any] = Helper,
        wall: Callable[[], float] = time.time,
        clock: Callable[[], float] = time.perf_counter,
        stream_latency: str | float | None = None,
    ):
        self._devices = (input_device, output_device)
        self._blocksize = blocksize
        self._echo_cancel = echo_cancel
        self._noise_suppression = noise_suppression
        self._on_failed = on_failed
        self._helper_factory = helper_factory
        self._wall = wall
        self._clock = clock
        self._stream_latency = stream_latency
        self._anomalies: deque[tuple[str, float, float, int]] = deque(maxlen=ANOMALIES)
        self._gc_start = 0.0
        self._lock = threading.Lock()
        self._handles = 0
        self._helper: Any = None
        self._rings: tuple[SampleRing, SampleRing, SampleRing, SampleRing] | None = None
        self._block = np.zeros((blocksize, 1), np.float32)
        self._quiet = np.zeros(blocksize, np.float32)
        self._lead = max(round(LEAD_S * PLAY_RATE), 2 * blocksize)
        self._play_capacity = max(PLAY_RING, self._lead + blocksize)
        self._play: Callable[..., None] | None = None
        self._hear: tuple[Callable[..., None], int] | None = None
        self._cleaned = np.zeros(0, np.float32)
        self._stamps: deque[float] = deque()
        self._stamp_frame = 0
        self._released = 0
        self._readies = 0
        self._offset = 0
        self._dropouts = 0
        self._latency: dict[int, float] = {}
        self._latency_logged: float | None = None
        self._spans = EchoSpans(dump, self._flush_timing)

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
        with self._lock:
            if self._helper is None:
                self._open()

    def _stop(self, side: str) -> None:
        if side == "output":
            self._play = None
        else:
            self._hear = None

    def _release(self) -> None:
        with self._lock:
            self._handles -= 1
            if self._handles or self._helper is None:
                return
            helper, self._helper = self._helper, None
        try:
            helper.close()
        finally:
            self._end()

    def _end(self) -> None:
        if self._gc_hook in gc.callbacks:
            gc.callbacks.remove(self._gc_hook)
        self._spans.close(self._dropouts)
        self._flush_timing()
        self._close_rings()

    def _close_rings(self) -> None:
        for ring in self._rings:
            ring.unlink()
            ring.close()
        self._rings = None

    def _open(self) -> None:
        rings = (
            SampleRing.create(self._play_capacity, np.float32),
            SampleRing.create(FRAME_RING, FRAME_RECORD),
            SampleRing.create(ANOMALY_RING, ANOMALY_RECORD),
            SampleRing.create(self._play_capacity, np.float32),
        )
        rings[0].write(np.zeros(self._lead, np.float32))
        rings[3].write(np.zeros(self._lead, np.float32))
        self._rings = rings
        self._cleaned = np.zeros(0, np.float32)
        self._stamps.clear()
        self._stamp_frame = self._released = self._readies = self._offset = self._dropouts = 0
        spec = {
            "play": {"name": rings[0].name, "capacity": self._play_capacity},
            "frames": {"name": rings[1].name, "capacity": FRAME_RING},
            "anomalies": {"name": rings[2].name, "capacity": ANOMALY_RING},
            "cue": {"name": rings[3].name, "capacity": self._play_capacity},
            "input_device": self._devices[0],
            "output_device": self._devices[1],
            "blocksize": self._blocksize,
            "latency": self._stream_latency,
            "echo_cancel": self._echo_cancel,
            "noise_suppression": self._noise_suppression,
        }
        helper = self._helper_factory(
            name="audio",
            module="jarvis.audio.audio_helper",
            spec=spec,
            on_ready=self._ready,
            on_failed=self._on_failed,
            on_wake=self._pump,
        )
        try:
            helper.start()
        except HelperError:
            self._close_rings()
            raise
        self._helper = helper
        gc.callbacks.append(self._gc_hook)

    def _ready(self, payload: dict[str, Any]) -> None:
        if self._readies:
            self._offset = self._dropouts
        self._readies += 1
        if payload["mode"] == "duplex":
            logger.info("Duplex audio on input {} and output {}", *self._devices)
        else:
            logger.warning(
                "Duplex audio on input {} and output {} failed ({}); opening separate streams",
                *self._devices,
                payload["reason"],
            )

    def _pump(self) -> None:
        play_ring, frame_ring, anomaly_ring, cue_ring = self._rings
        latency_seen = False
        for kind, wall, ms in anomaly_ring.read(ANOMALY_RING).tolist():
            if kind == UNDERFLOW:
                logger.warning("Speaker underflow")
            elif kind == CLOCKS:
                logger.info("Separate audio streams: their clocks differ by {:.1f} ms", ms)
            elif kind == SWAP:
                logger.debug("Echo canceller renewed at the start of a reply after an audio slip")
            elif kind in (IN_LATENCY, OUT_LATENCY):
                self._latency[kind] = ms
                latency_seen = True
            else:
                self._anomalies.append((KINDS[kind], wall, ms, 0))
        if latency_seen:
            self._log_latency()
        records = frame_ring.read(FRAME_RING)
        if len(records):
            near = records["near"].reshape(-1)
            far = records["far"].reshape(-1)
            cleaned = records["cleaned"].reshape(-1)
            self._dropouts = self._offset + int(records["dropouts"][-1])
            self._spans.add(near, far, cleaned, self._dropouts)
            self._stamps.extend(records["stamp"].tolist())
            self._cleaned = np.concatenate((self._cleaned, cleaned))
            self._deliver(int(np.bitwise_or.reduce(records["flags"])))
        lead = self._lead
        while play_ring.available() < lead and play_ring.free() >= len(self._block):
            play = self._play
            info = SimpleNamespace(cue=self._quiet)
            if play is None:
                self._block.fill(0)
            else:
                play(self._block, len(self._block), info, sd.CallbackFlags())
            play_ring.write(self._block[:, 0])
            cue_ring.write(info.cue)

    def _log_latency(self) -> None:
        now = self._clock()
        if self._latency_logged is not None and now - self._latency_logged < LATENCY_LOG_S:
            return
        self._latency_logged = now
        sides = [self._latency.get(kind, float("nan")) for kind in (IN_LATENCY, OUT_LATENCY)]
        text = [f"{ms:.1f} ms" if ms == ms else "?" for ms in sides]
        logger.debug("Audio latency: input {}, output {}", *text)

    def _gc_hook(self, phase: str, info: dict[str, int]) -> None:
        if phase == "start":
            self._gc_start = self._clock()
            return
        pause = self._clock() - self._gc_start
        if pause > GC_PAUSE_S:
            self._anomalies.append(("gc", self._wall(), pause * 1000, info["generation"]))

    def _flush_timing(self) -> None:
        found: dict[str, list[float]] = {kind: [] for kind in (*KINDS.values(), "gc")}
        generations: list[int] = []
        while self._anomalies:
            kind, _, ms, generation = self._anomalies.popleft()
            found[kind].append(ms)
            if kind == "gc":
                generations.append(generation)
        parts = []
        for kind, label in (
            ("dac", "DAC steps"),
            ("late", "late callbacks"),
            ("gap", "playback gaps"),
            ("overrun", "lost microphone frames"),
            ("gc", "GC pauses"),
        ):
            values = found[kind]
            if not values:
                continue
            detail = f"max {max(values):.1f} ms"
            if kind == "gc":
                detail += f", gen {generations[values.index(max(values))]}"
            listed = ", ".join(f"{value:.1f}" for value in values)
            parts.append(f"{len(values)} {label} ({detail}; ms: {listed})")
        if parts:
            routine = all(kind == "gc" for kind, values in found.items() if values)
            log = logger.debug if routine else logger.warning
            log("audio timing: {}", ", ".join(parts))

    def _deliver(self, flags: int) -> None:
        hear = self._hear
        size = MIC_BLOCK if hear is None else hear[1]
        while len(self._cleaned) >= size:
            block = self._cleaned[:size].reshape(-1, 1)
            self._cleaned = self._cleaned[size:]
            ts = self._stamp(self._released)
            self._released += size
            if hear is not None:
                hear[0](block, size, StampedTime(ts), _input_status(flags))

    def _stamp(self, index: int) -> float:
        frame, offset = divmod(index, FRAME)
        while self._stamp_frame < frame:
            self._stamps.popleft()
            self._stamp_frame += 1
        return self._stamps[0] + offset / RATE


def _input_status(flags: int) -> sd.CallbackFlags:
    status = sd.CallbackFlags()
    status.input_overflow = bool(flags & INPUT_OVERFLOW)
    status.input_underflow = bool(flags & INPUT_UNDERFLOW)
    return status

