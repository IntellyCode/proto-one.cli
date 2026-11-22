import numpy as np

from jarvis.audio.levels import block_levels, dbfs

TINY = 1e-20


class EchoMetrics:
    """Levels and echo-return loss of 16 kHz float32 signals.

    `level_dbfs` is the RMS of a signal in dBFS. `erle_db` is ten times the base-10 logarithm of
    the energy of `before` over the energy of `after`, two signals of one span. `floor_dbfs` is
    the `floor_percentile` of the block levels of a signal, the room floor `ForegroundGate`
    reads.
    """

    def __init__(self, floor_percentile: float):
        self._floor_percentile = floor_percentile

    def level_dbfs(self, samples: np.ndarray) -> float:
        """Returns the RMS level of `samples` in dBFS."""
        return dbfs(float(np.sqrt(np.mean(np.square(samples, dtype=np.float64)))))

    def erle_db(self, before: np.ndarray, after: np.ndarray) -> float:
        """Returns the energy ratio of `before` to `after` in dB."""
        energy_before = float(np.sum(np.square(before, dtype=np.float64)))
        energy_after = float(np.sum(np.square(after, dtype=np.float64)))
        return 10.0 * float(np.log10((energy_before + TINY) / (energy_after + TINY)))

    def floor_dbfs(self, samples: np.ndarray) -> float:
        """Returns the `floor_percentile` of the block levels of `samples` in dBFS."""
        return float(np.percentile(block_levels(samples), self._floor_percentile))
