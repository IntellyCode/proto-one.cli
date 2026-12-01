import re
import time
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest
import soxr
from loguru import logger

from jarvis.audio.duplex_audio import DuplexAudio
from jarvis.audio.duplex_child import ANOMALY_RECORD, FRAME_RECORD, PLAY_RATE, DuplexChild
from jarvis.audio.echo_canceller import EchoCanceller
from jarvis.audio.echo_reset import EchoReset
from jarvis.audio.two_stream_child import TwoStreamChild
from jarvis.helpers.helper_error import HelperError
from jarvis.helpers.sample_ring import SampleRing

BLOCK = 480
MIC_BLOCK = 512
DELAY = 960
LOG = Path("unused-audio.log")


class FakeHelper:
    """An audio helper whose child callbacks the test drives by hand, in this thread.

    Each run attaches the rings by the spec's names, builds a `DuplexChild` (or a
    `TwoStreamChild` for `mode="separate"`) whose tick is the given `on_wake`, and calls
    `on_ready`; so each driven callback runs the pump. `run` again stands for a restart.
    """

    def __init__(
        self,
        mode: str = "duplex",
        fail: bool = False,
        clock: Callable[[], float] = time.perf_counter,
        wall: Callable[[], float] = time.time,
        **kwargs: Any,
    ):
        self.kwargs = kwargs
        self.spec = kwargs["spec"]
        self.mode = mode
        self.fail = fail
        self.clock = clock
        self.wall = wall
        self.closed = False
        self.rings: list[SampleRing] = []

    def start(self):
        """Runs the helper once, or raises `HelperError` when it fails."""
        if self.fail:
            raise HelperError("audio helper exited with code 1")
        self.run()

    def run(self):
        """Attaches the rings, builds a child and reports ready."""
        rings = [
            SampleRing.attach(self.spec[key]["name"], self.spec[key]["capacity"], dtype)
            for key, dtype in (
                ("play", np.float32),
                ("frames", FRAME_RECORD),
                ("anomalies", ANOMALY_RECORD),
                ("cue", np.uint8),
            )
        ]
        self.rings.extend(rings)
        noise_suppression, echo_cancel = self.spec["noise_suppression"], self.spec["echo_cancel"]
        echo = EchoReset(
            lambda: EchoCanceller(noise_suppression, echo_cancel),
            PLAY_RATE if self.mode == "duplex" else 16_000,
            lambda: self.child.swapped(),
        )
        child = DuplexChild if self.mode == "duplex" else TwoStreamChild
        self.child = child(*rings, echo, self.kwargs["on_wake"], self.wall, self.clock)
        ready = {"mode": self.mode}
        if self.mode == "separate":
            ready["reason"] = "Invalid sample rate"
        self.kwargs["on_ready"](ready)

    def callback(self, indata, outdata, frames, time_info, status):
        """Runs one duplex callback."""
        self.child.callback(indata, outdata, frames, time_info, status)

    def close(self):
        """Detaches the rings."""
        self.closed = True
        for ring in self.rings:
            ring.close()


def audio(helpers: list[FakeHelper], blocksize: int = BLOCK, **options: Any) -> DuplexAudio:
    """A `DuplexAudio` whose helpers are `FakeHelper`s built with `options`, kept in `helpers`."""
    failures = options.pop("failures", [])
    latency = options.pop("latency", None)

    def factory(**kwargs: Any) -> FakeHelper:
        helpers.append(FakeHelper(**options, **kwargs))
        return helpers[-1]

    return DuplexAudio(
        None,
        None,
        blocksize,
        True,
        False,
        LOG,
        failures.append,
        helper_factory=factory,
        stream_latency=latency,
    )


def speaker(duplex: DuplexAudio, player: Callable[..., None], blocksize: int = BLOCK):
    """The output handle with `player` as its callback."""
    return duplex.output_stream(
        samplerate=24_000,
        blocksize=blocksize,
        device=None,
        channels=1,
        dtype="float32",
        callback=player,
    )


def microphone(duplex: DuplexAudio, hear: Callable[..., None]):
    """The input handle with `hear` as its callback."""
    return duplex.input_stream(
        samplerate=16_000,
        blocksize=MIC_BLOCK,
        device=None,
        channels=1,
        dtype="float32",
        callback=hear,
    )


def speech_like(seconds: float, seed: int) -> np.ndarray:
    """Band-limited noise with a syllable-rate envelope, 24 kHz."""
    rng = np.random.default_rng(seed)
    n = round(seconds * 24_000)
    noise = np.convolve(rng.standard_normal(n), np.ones(6) / 6, mode="same")
    envelope = 0.6 + 0.4 * np.sin(2 * np.pi * 4 * np.arange(n) / 24_000)
    return (0.2 * noise * envelope).astype(np.float32)


def test_the_microphone_hears_the_room_with_the_played_echo_removed():
    helpers: list[FakeHelper] = []
    duplex = audio(helpers)
    played = speech_like(8.0, 1)
    position = [0]

    def player(outdata, frames, time_info, status):
        outdata[:, 0] = played[position[0] : position[0] + frames]
        position[0] += frames

    heard: list[np.ndarray] = []
    output = speaker(duplex, player)
    mic = microphone(duplex, lambda block, frames, info, status: heard.append(block[:, 0].copy()))
    output.start()
    mic.start()
    steps = len(played) // BLOCK
    echo = np.zeros(DELAY + steps * BLOCK, np.float32)
    status = SimpleNamespace(input_overflow=False, output_underflow=False)
    raw: list[np.ndarray] = []
    for step in range(steps):
        near = echo[step * BLOCK : (step + 1) * BLOCK].reshape(-1, 1).copy()
        raw.append(near[:, 0].copy())
        out = np.zeros((BLOCK, 1), np.float32)
        time_info = SimpleNamespace(inputBufferAdcTime=1.0, currentTime=1.01)
        helpers[0].callback(near, out, BLOCK, time_info, status)
        echo[DELAY + step * BLOCK : DELAY + (step + 1) * BLOCK] = 0.5 * out[:, 0]
    cleaned = np.concatenate(heard)
    room = np.concatenate(raw)
    half_clean = cleaned[len(cleaned) // 2 :]
    half_mic = room[len(room) // 2 :]
    removed = 10 * np.log10(np.mean(half_mic**2) / max(np.mean(half_clean**2), 1e-12))
    assert removed >= 25.0
    output.close()
    mic.close()
    assert helpers[0].closed
    assert helpers[0].kwargs["module"] == "jarvis.audio.audio_helper"


def test_separate_streams_log_the_warning_and_the_clocks_and_remove_the_echo():
    helpers: list[FakeHelper] = []
    duplex = audio(helpers, mode="separate")
    played = speech_like(8.0, 3)
    position = [0]

    def player(outdata, frames, time_info, status):
        outdata[:, 0] = played[position[0] : position[0] + frames]
        position[0] += frames

    heard: list[np.ndarray] = []
    lines: list[tuple[str, str]] = []
    sink = logger.add(
        lambda message: lines.append((message.record["level"].name, message.record["message"])),
        level="INFO",
    )
    output = speaker(duplex, player)
    mic = microphone(duplex, lambda block, frames, info, status: heard.append(block[:, 0].copy()))
    output.start()
    mic.start()
    lead = duplex._lead
    spoken = np.concatenate((np.zeros(lead, np.float32), played))
    echo16 = 0.5 * soxr.resample(spoken, 24_000, 16_000).astype(np.float32)
    echo16 = np.concatenate((np.zeros(640, np.float32), echo16))
    status = SimpleNamespace(input_overflow=False, input_underflow=False, output_underflow=False)
    raw: list[np.ndarray] = []
    sent = 0
    for i in range(0, round(7.5 * 16_000) // MIC_BLOCK * MIC_BLOCK, MIC_BLOCK):
        adc = 10.0 + i / 16_000
        while 10.0 + sent / 24_000 <= adc + 0.1:
            out = np.zeros((BLOCK, 1), np.float32)
            dac = 10.0 + sent / 24_000
            info = SimpleNamespace(outputBufferDacTime=dac, currentTime=dac - 0.02)
            helpers[0].child.play_callback(out, BLOCK, info, status)
            sent += BLOCK
        near = echo16[i : i + MIC_BLOCK].reshape(-1, 1).copy()
        raw.append(near[:, 0].copy())
        info = SimpleNamespace(inputBufferAdcTime=adc, currentTime=adc + 0.032)
        helpers[0].child.hear_callback(near, MIC_BLOCK, info, status)
    logger.remove(sink)
    output.close()
    mic.close()
    warnings = [text for level, text in lines if level == "WARNING"]
    assert warnings[0] == (
        "Duplex audio on input None and output None failed (Invalid sample rate); "
        "opening separate streams"
    )
    clocks = "Separate audio streams: their clocks differ by"
    assert any(text.startswith(clocks) for _, text in lines)
    cleaned = np.concatenate(heard)
    room = np.concatenate(raw)[: len(cleaned)]
    half_clean = cleaned[len(cleaned) // 2 :]
    half_mic = room[len(room) // 2 :]
    removed = 10 * np.log10(np.mean(half_mic**2) / max(np.mean(half_clean**2), 1e-12))
    assert removed >= 25.0


def test_a_helper_that_fails_to_start_raises_and_unlinks_the_rings():
    helpers: list[FakeHelper] = []
    duplex = audio(helpers, fail=True)
    output = speaker(duplex, lambda outdata, frames, time_info, status: outdata.fill(0))
    with pytest.raises(HelperError):
        output.start()
    with pytest.raises(FileNotFoundError):
        SampleRing.attach(helpers[0].spec["play"]["name"], 1, np.float32)
    assert duplex._helper is None


def test_a_restart_resumes_playback_in_order_with_rising_stamps():
    helpers: list[FakeHelper] = []
    now = [0.0]
    duplex = audio(helpers, wall=lambda: 100.0 + now[0], clock=lambda: now[0])
    position = [0]

    def player(outdata, frames, time_info, status):
        outdata[:, 0] = (np.arange(position[0], position[0] + frames) + 1) * 1e-5
        position[0] += frames

    stamps: list[float] = []
    lines: list[str] = []
    sink = logger.add(lambda message: lines.append(message.record["message"]), level="INFO")
    output = speaker(duplex, player)
    mic = microphone(duplex, lambda block, frames, time_info, status: stamps.append(time_info.ts))
    output.start()
    mic.start()
    played: list[np.ndarray] = []

    def drive(count: int, overflow_every: int) -> None:
        for step in range(count):
            status = SimpleNamespace(
                input_overflow=step % overflow_every == 0, output_underflow=False
            )
            out = np.zeros((BLOCK, 1), np.float32)
            info = SimpleNamespace(inputBufferAdcTime=1.0, currentTime=1.01)
            helpers[0].callback(np.zeros((BLOCK, 1), np.float32), out, BLOCK, info, status)
            now[0] += BLOCK / 24_000
            played.append(out[:, 0].copy())

    drive(30, 10)
    played.pop()
    helpers[0].run()
    drive(30, 15)
    output.close()
    mic.close()
    logger.remove(sink)
    values = np.concatenate(played)
    indices = np.round(values[values > 0] / 1e-5).astype(int)
    steps = np.diff(indices)
    assert (steps >= 1).all()
    assert steps.sum() - (len(steps)) <= BLOCK
    assert np.all(np.diff(stamps) > 0)
    dropouts = [int(n) for n in re.findall(r"dropouts (-?\d+)", " ".join(lines))]
    assert dropouts and min(dropouts) >= 0
    assert duplex._dropouts == 5


def test_a_stopped_helper_reaches_the_failure_callback():
    helpers: list[FakeHelper] = []
    failures: list[str] = []
    duplex = audio(helpers, failures=failures)
    output = speaker(duplex, lambda outdata, frames, time_info, status: outdata.fill(0))
    output.start()
    helpers[0].kwargs["on_failed"]("audio helper stopped after 3 exits within 60 s")
    output.close()
    assert failures == ["audio helper stopped after 3 exits within 60 s"]


def timing_run(
    steps: list[tuple[float, float]],
    latency: str | float | None = None,
    spoken: int = 10,
    level: str = "WARNING",
    speaking: Callable[[int], bool] | None = None,
) -> tuple[list[str], FakeHelper]:
    """Drives a duplex stream through `steps` of (clock, DAC time) per callback.

    The player speaks in its first `spoken` callbacks and is silent after them, or where
    `speaking` holds. Returns the messages logged at `level` and above and the helper.
    """
    helpers: list[FakeHelper] = []
    now = [0.0]
    calls = [0]
    duplex = audio(helpers, clock=lambda: now[0], latency=latency)

    def player(outdata, frames, time_info, status):
        outdata.fill(0.1 if (speaking or (lambda n: n < spoken))(calls[0]) else 0)
        calls[0] += 1

    output = speaker(duplex, player)
    output.start()
    messages: list[str] = []
    sink = logger.add(lambda message: messages.append(message.record["message"]), level=level)
    status = SimpleNamespace(input_overflow=False, output_underflow=False)
    near = np.zeros((BLOCK, 1), np.float32)
    out = np.zeros((BLOCK, 1), np.float32)
    for clock, dac in steps:
        now[0] = clock
        info = SimpleNamespace(inputBufferAdcTime=1.0, currentTime=1.01, outputBufferDacTime=dac)
        helpers[0].callback(near, out, BLOCK, info, status)
    logger.remove(sink)
    output.close()
    return messages, helpers[0]


def clean_steps(count: int, start: int = 0) -> list[tuple[float, float]]:
    return [(0.02 * i, 1.0 + 0.02 * i) for i in range(start, start + count)]


def test_a_dac_jump_and_a_late_callback_are_logged_at_the_end_of_the_span():
    steps = clean_steps(5)
    steps += [(0.18 + 0.02 * i, 1.12 + 0.02 * i) for i in range(90)]
    messages, _ = timing_run(steps)
    line = next(message for message in messages if message.startswith("audio timing"))
    assert "1 DAC steps (max 40.0 ms" in line
    assert "1 late callbacks (max 100.0 ms" in line


def test_the_pump_flags_the_blocks_whose_player_reports_a_cue():
    helpers: list[FakeHelper] = []
    duplex = audio(helpers)

    def player(outdata, frames, time_info, status):
        outdata.fill(0.1)
        time_info.cue = True

    handle = speaker(duplex, player)
    handle.start()
    for _ in range(12):
        out = np.zeros((BLOCK, 1), np.float32)
        info = SimpleNamespace(inputBufferAdcTime=1.0, currentTime=1.01)
        quiet = SimpleNamespace(input_overflow=False, output_underflow=False)
        helpers[0].callback(np.zeros((BLOCK, 1), np.float32), out, BLOCK, info, quiet)
    cue_ring = duplex._rings[3]
    flags = cue_ring.read(cue_ring.available())
    assert len(flags) >= BLOCK
    assert flags[-BLOCK:].all()


def test_a_clean_callback_sequence_logs_no_timing():
    messages, _ = timing_run(clean_steps(100))
    assert not any(message.startswith("audio timing") for message in messages)


def test_the_latency_setting_reaches_the_audio_helper_spec():
    _, process = timing_run(clean_steps(1), latency="high")
    assert process.spec["latency"] == "high"
    _, process = timing_run(clean_steps(1))
    assert process.spec["latency"] is None


def test_the_play_lead_is_two_blocks_when_a_block_exceeds_the_default_lead():
    helpers: list[FakeHelper] = []
    duplex = audio(helpers, blocksize=2400)
    output = speaker(duplex, lambda outdata, frames, time_info, status: outdata.fill(0), 2400)
    output.start()
    ring = helpers[0].rings[0]
    assert ring.available() == 4800
    assert helpers[0].spec["play"]["capacity"] >= 3 * 2400
    output.close()
    assert audio([])._lead == 2400


def test_a_swap_logs_its_line_at_the_first_reply_after_a_slip():
    steps = clean_steps(5) + [(0.14 + 0.02 * i, 1.14 + 0.02 * i) for i in range(5)]
    steps += clean_steps(100, start=10)
    messages, _ = timing_run(steps, level="INFO", speaking=lambda n: n < 3 or n >= 95)
    swaps = [m for m in messages if m.startswith("Echo canceller renewed")]
    assert swaps == ["Echo canceller renewed at the start of a reply after an audio slip"]


def test_latency_records_within_a_second_log_one_line():
    steps = clean_steps(5) + [(0.14 + 0.02 * i, 1.14 + 0.02 * i) for i in range(5)]
    messages, _ = timing_run(steps, level="INFO")
    lines = [m for m in messages if m.startswith("Audio latency")]
    assert len(lines) == 1
    assert lines[0].startswith("Audio latency: input ")
