from types import SimpleNamespace

import numpy as np
import pytest
import soxr

from jarvis.audio.duplex_child import (
    ANOMALY_RECORD,
    CLOCKS,
    FRAME_RECORD,
    GAP,
    IN_LATENCY,
    OUT_LATENCY,
    PLAY_RATE,
    SWAP,
)
from jarvis.audio.echo_canceller import FRAME, EchoCanceller
from jarvis.audio.echo_canceller import RATE as ECHO_RATE
from jarvis.audio.echo_reset import EchoReset
from jarvis.audio.two_stream_child import TwoStreamChild
from jarvis.helpers.sample_ring import SampleRing
from tests.audio.echo_recordings import RATE, recording, second_half_db

BLOCK = 512
PLAY_BLOCK = 480
START = 1000.0
OFFSET_S = 0.04
QUIET = SimpleNamespace(input_overflow=False, input_underflow=False, output_underflow=False)


class Rings:
    """The three rings of a two-stream child, with the child itself."""

    def __init__(self, play_capacity: int = 24_000, wall: float = 5000.0):
        self.play = SampleRing.create(play_capacity, np.float32)
        self.frames = SampleRing.create(64, FRAME_RECORD)
        self.anomalies = SampleRing.create(64, ANOMALY_RECORD)
        self.cue = SampleRing.create(play_capacity, np.float32)
        self.echo = EchoReset(lambda: EchoCanceller(False, True), ECHO_RATE, self._swapped)
        self.child = TwoStreamChild(
            self.play,
            self.frames,
            self.anomalies,
            self.cue,
            self.echo,
            lambda: None,
            wall=lambda: wall,
        )

    def _swapped(self):
        self.child.swapped()

    def speak(self, dac: float, current: float | None = None) -> np.ndarray:
        """Runs one output callback at `dac` and returns the played block."""
        out = np.zeros((PLAY_BLOCK, 1), np.float32)
        info = SimpleNamespace(outputBufferDacTime=dac, currentTime=current or dac - 0.02)
        self.child.play_callback(out, PLAY_BLOCK, info, QUIET)
        return out[:, 0]

    def hear(self, block: np.ndarray, adc: float, current: float) -> np.ndarray:
        """Runs one input callback and returns the frame records it wrote."""
        info = SimpleNamespace(inputBufferAdcTime=adc, currentTime=current)
        self.child.hear_callback(block.reshape(-1, 1), len(block), info, QUIET)
        return self.frames.read(64)

    def close(self):
        """Removes the rings."""
        for ring in (self.play, self.frames, self.anomalies, self.cue):
            ring.unlink()
            ring.close()


@pytest.fixture
def rings():
    made = Rings()
    yield made
    made.close()


def test_the_echo_falls_30_db_with_the_reference_40_ms_off():
    mic = recording("3_echo_plain")
    ref24 = soxr.resample(recording("3_echo_ref"), RATE, PLAY_RATE).astype(np.float32)
    made = Rings(play_capacity=len(ref24))
    try:
        made.play.write(ref24)
        played = 0
        cleaned: list[np.ndarray] = []
        whole = len(mic) // BLOCK * BLOCK
        for i in range(0, whole, BLOCK):
            adc = START + i / RATE
            while played + PLAY_BLOCK <= len(ref24):
                dac = START - OFFSET_S + played / PLAY_RATE
                if dac > adc + 0.1:
                    break
                made.speak(dac)
                played += PLAY_BLOCK
            records = made.hear(mic[i : i + BLOCK], adc, adc + BLOCK / RATE)
            cleaned.append(records["cleaned"].reshape(-1))
        assert second_half_db(mic) - second_half_db(np.concatenate(cleaned)) >= 30.0
    finally:
        made.close()


def test_each_frame_is_stamped_from_its_callbacks_adc_time(rings: Rings):
    stamps: list[float] = []
    for i in range(6):
        adc = 10.0 + i * BLOCK / RATE
        stamps.extend(rings.hear(np.zeros(BLOCK, np.float32), adc, adc + 0.02)["stamp"].tolist())
    assert np.allclose(np.diff(stamps), FRAME / RATE)
    assert stamps[0] == pytest.approx(5000.0 - 0.02)


def test_a_short_play_ring_plays_zeros_and_records_a_gap(rings: Rings):
    rings.play.write(np.full(PLAY_BLOCK - 120, 0.25, np.float32))
    out = rings.speak(1.0)
    assert (out[: PLAY_BLOCK - 120] == 0.25).all() and (out[PLAY_BLOCK - 120 :] == 0).all()
    kind, _, ms = [row for row in rings.anomalies.read(8).tolist() if row[0] == GAP][0]
    assert ms == pytest.approx(120 / PLAY_RATE * 1000)


def test_the_first_callbacks_of_both_streams_record_their_clock_difference(rings: Rings):
    rings.play.write(np.zeros(4 * PLAY_BLOCK, np.float32))
    rings.speak(50.0, current=50.0)
    rings.hear(np.zeros(BLOCK, np.float32), 49.99, 49.985)
    rings.speak(50.02, current=50.02)
    rings.hear(np.zeros(BLOCK, np.float32), 50.02, 50.0)
    clocks = [ms for kind, _, ms in rings.anomalies.read(64).tolist() if kind == CLOCKS]
    assert len(clocks) == 1
    assert clocks[0] == pytest.approx(15.0, abs=2.0)


OVERFLOW = SimpleNamespace(input_overflow=True, input_underflow=False, output_underflow=False)


def test_an_input_flag_marks_the_canceller_and_writes_the_input_latency(rings: Rings):
    block = np.zeros(BLOCK, np.float32)
    rings.hear(block, 10.0, 10.03)
    rings.anomalies.read(64)
    info = SimpleNamespace(inputBufferAdcTime=10.04, currentTime=10.05)
    rings.child.hear_callback(block.reshape(-1, 1), BLOCK, info, OVERFLOW)
    found = {kind: ms for kind, _, ms in rings.anomalies.read(64).tolist()}
    assert found[IN_LATENCY] == pytest.approx(10.0, abs=0.01)
    assert rings.echo._stale


def test_the_first_output_callback_writes_the_output_latency(rings: Rings):
    rings.speak(1.03, current=1.01)
    found = {kind: ms for kind, _, ms in rings.anomalies.read(64).tolist()}
    assert found[OUT_LATENCY] == pytest.approx(20.0, abs=0.01)
    assert not rings.echo._stale


def test_a_reply_after_a_gap_of_zeros_with_the_mark_writes_one_swap(rings: Rings):
    block = np.zeros(BLOCK, np.float32)
    rings.hear(block, 10.0, 10.03)
    info = SimpleNamespace(inputBufferAdcTime=10.04, currentTime=10.05)
    rings.child.hear_callback(block.reshape(-1, 1), BLOCK, info, OVERFLOW)
    assert rings.echo.wait_spare(5.0)
    rings.play.write(np.full(8 * PLAY_BLOCK, 0.1, np.float32))
    for k in range(8):
        rings.speak(10.2 + k * 0.02, current=10.19 + k * 0.02)
    for i in range(4):
        adc = 10.2 + i * BLOCK / RATE
        rings.hear(block, adc, adc + 0.01)
    kinds = [kind for kind, _, _ in rings.anomalies.read(64).tolist()]
    assert kinds.count(SWAP) == 1
