import numpy as np

from jarvis.audio.mic_stream import BLOCK_SIZE

SILENCE_DBFS = -100.0


def dbfs(rms: float) -> float:
    """Returns the level of `rms` in dB relative to full scale, at least `SILENCE_DBFS`."""
    return max(SILENCE_DBFS, 20.0 * float(np.log10(max(rms, 1e-12))))


def block_levels(samples: np.ndarray) -> np.ndarray:
    """Returns the dBFS level of each whole microphone block of `samples`, at least one block."""
    count = max(1, len(samples) // BLOCK_SIZE)
    blocks = np.resize(samples, count * BLOCK_SIZE).reshape(count, BLOCK_SIZE)
    rms = np.sqrt(np.mean(np.square(blocks, dtype=np.float64), axis=1))
    return np.maximum(SILENCE_DBFS, 20.0 * np.log10(np.maximum(rms, 1e-12)))
