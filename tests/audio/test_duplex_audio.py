from types import SimpleNamespace
from typing import Any

import numpy as np
import sounddevice as sd
from loguru import logger

from jarvis.audio.duplex_audio import DuplexAudio
from jarvis.audio.echo_canceller import EchoCanceller

BLOCK = 480
MIC_BLOCK = 512
DELAY = 960


class FakeStream:
    """A stream whose callback the test drives by hand."""

    def __init__(self, **kwargs: Any):
        self.kwargs = kwargs
        self.callback = kwargs["callback"]
        self.started = False
        self.closed = False

    def start(self):
        """Marks the stream started."""
        self.started = True

    def stop(self):
        """Marks the stream stopped."""
        self.started = False

    def close(self):
        """Marks the stream closed."""
        self.closed = True


def speech_like(seconds: float, seed: int) -> np.ndarray:
    """Band-limited noise with a syllable-rate envelope, 24 kHz."""
    rng = np.random.default_rng(seed)
    n = round(seconds * 24_000)
    noise = np.convolve(rng.standard_normal(n), np.ones(6) / 6, mode="same")
    envelope = 0.6 + 0.4 * np.sin(2 * np.pi * 4 * np.arange(n) / 24_000)
    return (0.2 * noise * envelope).astype(np.float32)


def test_the_microphone_hears_the_room_with_the_played_echo_removed():
    streams: list[FakeStream] = []
    duplex = DuplexAudio(
        None,
        None,
        BLOCK,
        EchoCanceller(),
        stream_factory=lambda **kwargs: streams.append(FakeStream(**kwargs)) or streams[-1],
    )
    played = speech_like(8.0, 1)
    position = [0]

    def player(outdata, frames, time_info, status):
        outdata[:, 0] = played[position[0] : position[0] + frames]
        position[0] += frames

    heard: list[np.ndarray] = []
    speaker = duplex.output_stream(
        samplerate=24_000,
        blocksize=BLOCK,
        device=None,
        channels=1,
        dtype="float32",
        callback=player,
    )
    microphone = duplex.input_stream(
        samplerate=16_000,
        blocksize=MIC_BLOCK,
        device=None,
        channels=1,
        dtype="float32",
        callback=lambda block, frames, time_info, status: heard.append(block[:, 0].copy()),
    )
    speaker.start()
    microphone.start()
    echo = np.concatenate((np.zeros(DELAY, np.float32), 0.5 * played))
    status = SimpleNamespace(input_overflow=False, output_underflow=False)
    out = np.zeros((BLOCK, 1), np.float32)
    raw: list[np.ndarray] = []
    for start in range(0, len(played) - BLOCK + 1, BLOCK):
        near = echo[start : start + BLOCK].reshape(-1, 1)
        raw.append(near[:, 0].copy())
        time_info = SimpleNamespace(inputBufferAdcTime=1.0, currentTime=1.01)
        streams[0].callback(near, out, BLOCK, time_info, status)
    cleaned = np.concatenate(heard)
    mic = np.concatenate(raw)
    half_clean = cleaned[len(cleaned) // 2 :]
    half_mic = mic[len(mic) // 2 :]
    removed = 10 * np.log10(np.mean(half_mic**2) / max(np.mean(half_clean**2), 1e-12))
    assert removed >= 25.0
    speaker.close()
    microphone.close()
    assert streams[0].closed


def test_a_duplex_stream_that_cannot_open_gives_each_side_its_own_stream():
    opened: dict[str, FakeStream] = {}

    def refuse(**kwargs: Any):
        raise sd.PortAudioError("Invalid sample rate")

    def output(**kwargs: Any) -> FakeStream:
        opened["output"] = FakeStream(**kwargs)
        return opened["output"]

    def microphone(**kwargs: Any) -> FakeStream:
        opened["input"] = FakeStream(**kwargs)
        return opened["input"]

    duplex = DuplexAudio(
        None,
        None,
        BLOCK,
        EchoCanceller(),
        stream_factory=refuse,
        output_factory=output,
        input_factory=microphone,
    )
    duplex.output_stream(
        samplerate=24_000,
        blocksize=BLOCK,
        device=None,
        channels=1,
        dtype="float32",
        callback=lambda outdata, frames, time_info, status: outdata.fill(0),
    ).start()
    duplex.input_stream(
        samplerate=16_000,
        blocksize=MIC_BLOCK,
        device=None,
        channels=1,
        dtype="float32",
        callback=lambda block, frames, time_info, status: None,
    ).start()
    assert opened["output"].started and opened["input"].started


def timing_run(
    steps: list[tuple[float, float]], latency: str | float | None = None, spoken: int = 10
) -> tuple[list[str], FakeStream]:
    """Drives a duplex stream through `steps` of (clock, DAC time) per callback.

    The player speaks in the first `spoken` callbacks and is silent after them. Returns the
    WARNING messages logged and the stream.
    """
    streams: list[FakeStream] = []
    now = [0.0]
    calls = [0]
    duplex = DuplexAudio(
        None,
        None,
        BLOCK,
        EchoCanceller(),
        stream_factory=lambda **kwargs: streams.append(FakeStream(**kwargs)) or streams[-1],
        clock=lambda: now[0],
        stream_latency=latency,
    )

    def player(outdata, frames, time_info, status):
        outdata.fill(0.1 if calls[0] < spoken else 0)
        calls[0] += 1

    speaker = duplex.output_stream(
        samplerate=24_000,
        blocksize=BLOCK,
        device=None,
        channels=1,
        dtype="float32",
        callback=player,
    )
    speaker.start()
    messages: list[str] = []
    sink = logger.add(lambda message: messages.append(message.record["message"]), level="WARNING")
    status = SimpleNamespace(input_overflow=False, output_underflow=False)
    near = np.zeros((BLOCK, 1), np.float32)
    out = np.zeros((BLOCK, 1), np.float32)
    for clock, dac in steps:
        now[0] = clock
        info = SimpleNamespace(inputBufferAdcTime=1.0, currentTime=1.01, outputBufferDacTime=dac)
        streams[0].callback(near, out, BLOCK, info, status)
    logger.remove(sink)
    speaker.close()
    return messages, streams[0]


def clean_steps(count: int, start: int = 0) -> list[tuple[float, float]]:
    return [(0.02 * i, 1.0 + 0.02 * i) for i in range(start, start + count)]


def test_a_dac_jump_and_a_late_callback_are_logged_at_the_end_of_the_span():
    steps = clean_steps(5)
    steps += [(0.18 + 0.02 * i, 1.12 + 0.02 * i) for i in range(90)]
    messages, _ = timing_run(steps)
    line = next(message for message in messages if message.startswith("audio timing"))
    assert "1 DAC steps (max 40.0 ms" in line
    assert "1 late callbacks (max 100.0 ms" in line


def test_a_clean_callback_sequence_logs_no_timing():
    messages, _ = timing_run(clean_steps(90))
    assert not any(message.startswith("audio timing") for message in messages)


def test_the_latency_setting_reaches_the_stream_factory():
    _, stream = timing_run(clean_steps(1), latency="high")
    assert stream.kwargs["latency"] == "high"
    _, stream = timing_run(clean_steps(1))
    assert "latency" not in stream.kwargs
