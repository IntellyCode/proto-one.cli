import numpy as np

from jarvis.audio.echo_canceller import RATE

FLOOR = 1e-12


class EchoSpan:
    """The audio of one stretch of playback: what the microphone heard and what the canceller left.

    `add` takes one block of microphone samples, the reference read for it and the cleaned
    samples, all of one length. `summary` returns the span's log line with its length in
    seconds, the microphone and cleaned levels in dBFS (mean power), their difference as the
    decibels removed, and the dropouts the caller counted. `blocks` lists the added blocks as
    (microphone, reference, cleaned) triples of copies.
    """

    def __init__(self) -> None:
        self._samples = 0
        self._near = 0.0
        self._cleaned = 0.0
        self.blocks: list[tuple[np.ndarray, np.ndarray, np.ndarray]] = []

    def add(self, near: np.ndarray, far: np.ndarray, cleaned: np.ndarray) -> None:
        """Adds one block to the span."""
        self._samples += len(near)
        self._near += float(np.sum(np.square(near, dtype=np.float64)))
        self._cleaned += float(np.sum(np.square(cleaned, dtype=np.float64)))
        self.blocks.append((near.copy(), far.copy(), cleaned.copy()))

    def summary(self, dropouts: int) -> str:
        """Returns the span's log line."""
        near = _dbfs(self._near, self._samples)
        cleaned = _dbfs(self._cleaned, self._samples)
        return (
            f"Echo over playback: seconds={self._samples / RATE:.1f} "
            f"microphone_dbfs={near:.1f} cleaned_dbfs={cleaned:.1f} "
            f"removed_db={near - cleaned:.1f} dropouts={dropouts}"
        )


def _dbfs(energy: float, samples: int) -> float:
    return 10.0 * np.log10(max(energy / samples, FLOOR))
