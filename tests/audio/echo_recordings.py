from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

SESSION = Path(__file__).resolve().parents[2] / "data" / "echo_check" / "20261122-170105"
RATE = 16_000
LEAD_S = 0.5
PLAYBACK_S = 7.822875


def recording(name: str) -> np.ndarray:
    path = SESSION / f"{name}.wav"
    if not path.exists():
        pytest.skip(f"{path} is absent")
    samples, _ = sf.read(path, dtype="float32")
    return samples


def second_half_db(samples: np.ndarray) -> float:
    start = round((LEAD_S + PLAYBACK_S / 2) * RATE)
    end = round((LEAD_S + PLAYBACK_S) * RATE)
    span = samples[start:end]
    return float(20 * np.log10(np.sqrt(np.mean(span**2)) + 1e-12))
