from types import SimpleNamespace
from typing import Any

import numpy as np
import soxr
from loguru import logger

from jarvis.audio.echo_cancelled_input import EchoCancelledInput
from jarvis.audio.playback_reference import PlaybackReference
from tests.audio.echo_recordings import RATE, recording, second_half_db

BLOCK = 512
PLAY_BLOCK = 480
START = 1000.0
OFFSET_S = 0.04


class FakeInputStream:
    """An input stream whose callback the test calls block by block."""

    def __init__(self, callback: Any, **kwargs: Any):
        self.callback = callback
        self.kwargs = kwargs


def erle() -> float:
    """Second-half echo reduction in dB with the reference 40 ms off the microphone stamps."""
    mic = recording("3_echo_plain")
    ref = recording("3_echo_ref")
    reference = PlaybackReference()
    ref24 = soxr.resample(ref, RATE, 24_000)
    played = [0]

    def play_until(ts: float):
        while played[0] + PLAY_BLOCK <= len(ref24):
            dac = START - OFFSET_S + played[0] / 24_000
            if dac > ts:
                return
            reference.write(ref24[played[0] : played[0] + PLAY_BLOCK], dac)
            played[0] += PLAY_BLOCK

    received: list[np.ndarray] = []
    streams: list[FakeInputStream] = []

    def factory(**kwargs: Any) -> FakeInputStream:
        streams.append(FakeInputStream(**kwargs))
        return streams[-1]

    EchoCancelledInput(reference, factory)(
        samplerate=RATE,
        blocksize=BLOCK,
        device=None,
        channels=1,
        dtype="float32",
        callback=lambda block, frames, time_info, status: received.append(block[:, 0].copy()),
    )
    whole = len(mic) // BLOCK * BLOCK
    for i in range(0, whole, BLOCK):
        adc = START + i / RATE
        play_until(adc + 0.1)
        time_info = SimpleNamespace(inputBufferAdcTime=adc, currentTime=adc + BLOCK / RATE)
        streams[0].callback(mic[i : i + BLOCK].reshape(-1, 1), BLOCK, time_info, None)
    return second_half_db(mic) - second_half_db(np.concatenate(received))


def test_the_echo_falls_30_db_with_the_reference_40_ms_off():
    assert erle() >= 30.0


def test_each_block_is_stamped_from_its_callbacks_adc_time():
    streams: list[FakeInputStream] = []
    stamps: list[float] = []

    def factory(**kwargs: Any) -> FakeInputStream:
        streams.append(FakeInputStream(**kwargs))
        return streams[-1]

    EchoCancelledInput(PlaybackReference(), factory, wall=lambda: 5000.0)(
        samplerate=RATE,
        blocksize=BLOCK,
        device=None,
        channels=1,
        dtype="float32",
        callback=lambda block, frames, time_info, status: stamps.append(time_info.ts),
    )
    for i in range(6):
        adc = 10.0 + i * BLOCK / RATE
        time_info = SimpleNamespace(inputBufferAdcTime=adc, currentTime=adc + 0.02)
        streams[0].callback(np.zeros((BLOCK, 1), np.float32), BLOCK, time_info, None)
    assert np.allclose(np.diff(stamps), BLOCK / RATE)
    assert abs(stamps[0] - (5000.0 - 0.02)) < 0.011


def run_blocks(reference: PlaybackReference, count: int, dump: Any = None, stop: bool = False):
    """Feeds `count` silent microphone blocks and returns the echo lines logged."""
    streams: list[FakeInputStream] = []

    def factory(**kwargs: Any) -> FakeInputStream:
        streams.append(FakeInputStream(**kwargs))
        streams[-1].stop = lambda: None
        return streams[-1]

    opened = EchoCancelledInput(reference, factory, dump=dump)(
        samplerate=RATE,
        blocksize=BLOCK,
        device=None,
        channels=1,
        dtype="float32",
        callback=lambda block, frames, time_info, status: None,
    )
    lines: list[str] = []
    sink = logger.add(lines.append, format="{message}", level="INFO")
    try:
        for i in range(count):
            adc = START + i * BLOCK / RATE
            time_info = SimpleNamespace(inputBufferAdcTime=adc, currentTime=adc + BLOCK / RATE)
            streams[0].callback(np.zeros((BLOCK, 1), np.float32), BLOCK, time_info, None)
        if stop:
            opened.stop()
    finally:
        logger.remove(sink)
    return [line for line in lines if line.startswith("Echo over playback")]


def test_one_second_of_reference_then_silence_logs_one_echo_line():
    reference = PlaybackReference()
    reference.write(np.full(24_000, 0.1, np.float32), START)
    echo = run_blocks(reference, 100)
    assert len(echo) == 1
    assert "microphone" in echo[0] and "removed" in echo[0] and "dropouts 0" in echo[0]
    assert "playback 1.0 s" in echo[0]


def test_a_gap_between_clauses_stays_inside_one_span():
    reference = PlaybackReference()
    reference.write(np.full(12_000, 0.1, np.float32), START)
    reference.write(np.full(12_000, 0.1, np.float32), START + 1.0)
    echo = run_blocks(reference, 140)
    assert len(echo) == 1 and "playback 1.5 s" in echo[0]


def test_a_span_open_at_stop_is_logged_and_dumped_as_block_lists():
    class Dump:
        written: list = []

        def write(self, blocks):
            self.written.append(blocks)

    reference = PlaybackReference()
    reference.write(np.full(24_000, 0.1, np.float32), START)
    dump = Dump()
    echo = run_blocks(reference, 40, dump=dump, stop=True)
    assert len(echo) == 1 and len(dump.written) == 1
    assert isinstance(dump.written[0], list) and len(dump.written[0][0]) == 3
