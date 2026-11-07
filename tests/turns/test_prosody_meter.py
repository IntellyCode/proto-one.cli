import numpy as np
import pytest

from jarvis.turns.prosody_meter import SAMPLE_RATE, ProsodyMeter


def glide(f_start: float, f_end: float, seconds: float = 0.5, decay: float = 1.0) -> np.ndarray:
    n = round(seconds * SAMPLE_RATE)
    frequency = np.geomspace(f_start, f_end, n)
    phase = 2 * np.pi * np.cumsum(frequency) / SAMPLE_RATE
    level = np.geomspace(1.0, decay, n)
    return (0.3 * level * np.sin(phase)).astype(np.float32)


@pytest.fixture(scope="module")
def meter() -> ProsodyMeter:
    meter = ProsodyMeter()
    meter.warm()
    return meter


def test_falling_pitch_gives_its_slope_in_semitones_per_second(meter: ProsodyMeter):
    slope, _ = meter.measure(glide(150, 120))
    expected = 12 * np.log2(120 / 150) / 0.5
    assert slope == pytest.approx(expected, abs=1.5)


def test_rising_pitch_gives_a_positive_slope(meter: ProsodyMeter):
    slope, _ = meter.measure(glide(140, 200))
    assert slope == pytest.approx(12 * np.log2(200 / 140) / 0.5, abs=1.5)


def test_level_drop_compares_the_second_half_with_the_first(meter: ProsodyMeter):
    _, drop = meter.measure(glide(150, 150, decay=0.1))
    assert drop == pytest.approx(-10.0, abs=1.0)


def test_only_the_last_half_second_is_measured(meter: ProsodyMeter):
    audio = np.concatenate([np.zeros(SAMPLE_RATE, np.float32), glide(150, 150)])
    slope, drop = meter.measure(audio)
    assert slope == pytest.approx(0.0, abs=1.0)
    assert drop == pytest.approx(0.0, abs=0.5)


def test_silence_has_no_pitch_and_no_drop(meter: ProsodyMeter):
    slope, drop = meter.measure(np.zeros(SAMPLE_RATE, np.float32))
    assert slope is None
    assert drop == 0.0
