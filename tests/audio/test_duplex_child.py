from types import SimpleNamespace

import numpy as np
import pytest

from jarvis.audio.duplex_child import (
    ANOMALY_RECORD,
    DAC,
    FRAME_RECORD,
    GAP,
    LATE,
    PLAY_RATE,
    DuplexChild,
)
from jarvis.audio.echo_canceller import FRAME, EchoCanceller
from jarvis.helpers.sample_ring import SampleRing

BLOCK = 480


class Rings:
    """The three rings of a child, with the child itself."""

    def __init__(self):
        self.now = 0.0
        self.play = SampleRing.create(24_000, np.float32)
        self.frames = SampleRing.create(512, FRAME_RECORD)
        self.anomalies = SampleRing.create(64, ANOMALY_RECORD)
        self.ticks = 0
        self.child = DuplexChild(
            self.play,
            self.frames,
            self.anomalies,
            EchoCanceller(False, True),
            self._tick,
            wall=lambda: 100.0 + self.now,
            clock=lambda: self.now,
        )

    def _tick(self):
        self.ticks += 1

    def call(self, indata, dac=0.0, adc=1.0, current=1.01, status=None):
        """Runs one callback and returns the output block."""
        outdata = np.zeros((BLOCK, 1), np.float32)
        info = SimpleNamespace(inputBufferAdcTime=adc, currentTime=current, outputBufferDacTime=dac)
        status = status or SimpleNamespace(
            input_overflow=False, input_underflow=False, output_underflow=False
        )
        self.child.callback(indata, outdata, BLOCK, info, status)
        return outdata

    def close(self):
        """Removes the rings."""
        for ring in (self.play, self.frames, self.anomalies):
            ring.unlink()
            ring.close()


@pytest.fixture
def rings():
    made = Rings()
    yield made
    made.close()


def test_a_played_block_reaches_the_output_and_the_frame_reference(rings: Rings):
    played = np.linspace(-0.5, 0.5, 20 * BLOCK, dtype=np.float32)
    rings.play.write(played)
    silence = np.zeros((BLOCK, 1), np.float32)
    out = [rings.call(silence)[:, 0] for _ in range(20)]
    assert np.array_equal(np.concatenate(out), played)
    records = rings.frames.read(512)
    assert len(records) > 0
    assert records["far"].any()
    assert rings.ticks == 20


def test_a_short_play_ring_plays_zeros_and_records_a_gap(rings: Rings):
    rings.play.write(np.full(BLOCK - 120, 0.25, np.float32))
    out = rings.call(np.zeros((BLOCK, 1), np.float32))
    assert (out[: BLOCK - 120] == 0.25).all() and (out[BLOCK - 120 :] == 0).all()
    kind, _, ms = rings.anomalies.read(1)[0]
    assert kind == GAP
    assert ms == pytest.approx(120 / PLAY_RATE * 1000)


def test_a_late_callback_and_a_dac_step_land_in_the_anomaly_ring(rings: Rings):
    silence = np.zeros((BLOCK, 1), np.float32)
    for now, dac in [(0.00, 1.00), (0.02, 1.02), (0.12, 1.04), (0.14, 1.10)]:
        rings.now = now
        rings.call(silence, dac=dac)
    found = [(kind, round(float(ms))) for kind, _, ms in rings.anomalies.read(64).tolist()]
    assert [item for item in found if item[0] != GAP] == [(LATE, 100), (DAC, 60)]


def test_frame_stamps_advance_by_one_sixteen_thousandth_per_sample(rings: Rings):
    silence = np.zeros((BLOCK, 1), np.float32)
    held_back = round(rings.child._near.delay())
    for step in range(10):
        rings.now = 0.02 * step
        rings.call(silence)
    stamps = rings.frames.read(512)["stamp"]
    assert len(stamps) > 10
    assert stamps[0] == pytest.approx(100.0 - 0.01 - held_back / 16_000, abs=1e-6)
    assert np.allclose(np.diff(stamps), FRAME / 16_000, atol=1e-6)
