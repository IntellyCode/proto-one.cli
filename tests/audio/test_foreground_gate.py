from pathlib import Path

import numpy as np
import pytest

from jarvis.audio.foreground_gate import ForegroundGate
from jarvis.audio.mic_stream import BLOCK_SIZE, SAMPLE_RATE
from jarvis.config import JarvisConfig

ROOT = Path(__file__).parents[2]


def noise(dbfs: float, seconds: float, seed: int) -> np.ndarray:
    """Returns white noise of RMS level `dbfs`."""
    samples = np.random.default_rng(seed).standard_normal(round(seconds * SAMPLE_RATE))
    return (samples * 10 ** (dbfs / 20)).astype(np.float32)


def burst(dbfs: float, seconds: float) -> np.ndarray:
    """Returns a 220 Hz tone of RMS level `dbfs`."""
    t = np.arange(round(seconds * SAMPLE_RATE)) / SAMPLE_RATE
    return (np.sqrt(2) * 10 ** (dbfs / 20) * np.sin(2 * np.pi * 220.0 * t)).astype(np.float32)


def gate_over(room_dbfs: float, owner: tuple[float, bool] | None = None) -> ForegroundGate:
    """Returns a gate that heard about ten seconds of room noise at `room_dbfs`."""
    config = JarvisConfig.load(ROOT / "config" / "jarvis.yaml").audio
    gate = ForegroundGate(config, None if owner is None else lambda samples: owner)
    room = noise(room_dbfs, 320 * BLOCK_SIZE / SAMPLE_RATE, seed=1).reshape(-1, BLOCK_SIZE)
    for block in room:
        gate.hear(float(np.sqrt(np.mean(np.square(block)))))
    return gate


@pytest.mark.parametrize(
    ("room", "speech", "owner", "admitted"),
    [
        (-65.0, -50.0, None, True),
        (-35.0, -20.0, None, True),
        (-35.0, -30.0, None, False),
        (-35.0, -30.0, (0.62, True), True),
        (-35.0, -30.0, (0.20, False), False),
        (-35.0, -34.0, (0.62, True), False),
        (-90.0, -60.0, None, False),
    ],
)
def test_speech_is_foreground_by_its_margin_over_the_room(room, speech, owner, admitted):
    gate = gate_over(room, owner)
    assert gate.admits(burst(speech, 0.8), "speech") is admitted
