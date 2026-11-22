import numpy as np
import pytest
from tools.echo_check.echo_metrics import EchoMetrics

RATE = 16000


def test_erle_of_an_exactly_subtracted_echo_exceeds_40_db():
    rng = np.random.default_rng(1)
    reference = rng.standard_normal(RATE * 2).astype(np.float32) * 0.1
    delay = RATE * 30 // 1000
    echo = np.zeros_like(reference)
    echo[delay:] = reference[:-delay] * 10 ** (-20 / 20)
    cancelled = echo - echo
    assert EchoMetrics(50.0).erle_db(echo, cancelled) > 40.0


def test_floor_of_a_constant_tone_is_its_level():
    tone = 10 ** (-50 / 20) * np.sqrt(2) * np.sin(2 * np.pi * 440 * np.arange(RATE) / RATE)
    assert EchoMetrics(50.0).floor_dbfs(tone.astype(np.float32)) == pytest.approx(-50.0, abs=0.5)


def test_level_of_a_half_scale_square_wave_is_minus_6_db():
    square = np.tile(np.array([0.5, -0.5], np.float32), RATE // 2)
    assert EchoMetrics(50.0).level_dbfs(square) == pytest.approx(-6.02, abs=0.05)
