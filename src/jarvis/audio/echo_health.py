import queue
import threading

import numpy as np
from loguru import logger

from jarvis.audio.echo_canceller import RATE

Blocks = list[tuple[np.ndarray, np.ndarray, np.ndarray]]
TAPS = 1024
PRE_TAPS = 32
MAX_LAG_S = 0.3
MIN_REFERENCE_DBFS = -60.0
MIN_ECHO_OVER_OTHER_DB = 0.0
RIDGE = 1e-3
FLOOR = 1e-12


class EchoHealth:
    """Estimates, per playback span, how much of Jarvis's own echo the canceller removed.

    `report` queues a span's list of (microphone, reference, cleaned) blocks and returns at once;
    a daemon thread logs one DEBUG line per span, `line`. `line` finds the reference-to-microphone
    lag by cross-correlation, fits a `TAPS`-tap (64 ms) FIR by least squares from the lag-aligned
    reference to the microphone and to the cleaned signal, and reports the energy of the
    microphone's reference-explained part over that of the cleaned signal's, in decibels, with
    the lag in milliseconds and the energy of the microphone's reference-explained part over the
    rest of the microphone signal. The estimate reads unknown when the reference stands below
    `MIN_REFERENCE_DBFS` or the echo stands below the rest of the microphone signal
    (`MIN_ECHO_OVER_OTHER_DB`, 0 dB).
    """

    def __init__(self) -> None:
        self._queue: queue.SimpleQueue[Blocks] = queue.SimpleQueue()
        threading.Thread(target=self._drain, name="echo-health", daemon=True).start()

    def report(self, blocks: Blocks) -> None:
        """Queues the blocks of one span for the health line."""
        self._queue.put(blocks)

    def line(self, blocks: Blocks) -> str:
        """Returns the span's echo health line."""
        joined = zip(*blocks, strict=True)
        near, far, cleaned = (np.concatenate(part).astype(np.float64) for part in joined)
        length = f"Echo health: seconds={len(near) / RATE:.1f}"
        if _db(np.mean(far**2)) < MIN_REFERENCE_DBFS:
            return f"{length} state=unknown reason=reference-too-quiet"
        lag = _lag(near, far)
        delay = max(lag - PRE_TAPS, 0)
        aligned = np.concatenate([np.zeros(delay), far])[: len(near)]
        echo_near = _explained(aligned, near)
        echo_cleaned = _explained(aligned, cleaned)
        over_other = _db(np.sum(echo_near**2)) - _db(np.sum((near - echo_near) ** 2))
        if over_other < MIN_ECHO_OVER_OTHER_DB:
            return (
                f"{length} state=unknown reason=echo-under-other-sound "
                f"over_other_db={over_other:.1f}"
            )
        removed = _db(np.sum(echo_near**2)) - _db(np.sum(echo_cleaned**2))
        return (
            f"{length} removed_db={removed:.1f} lag_ms={lag * 1000 / RATE:.1f} "
            f"over_other_db={over_other:.1f}"
        )

    def _drain(self) -> None:
        while True:
            blocks = self._queue.get()
            try:
                logger.debug(self.line(blocks))
            except (ValueError, np.linalg.LinAlgError):
                logger.exception("Echo health failed")


def _db(energy: float) -> float:
    return 10.0 * np.log10(max(energy, FLOOR))


def _lag(near: np.ndarray, far: np.ndarray) -> int:
    size = 1 << (len(near) + len(far)).bit_length()
    cross = np.fft.irfft(np.fft.rfft(near, size) * np.conj(np.fft.rfft(far, size)), size)
    return int(np.argmax(np.abs(cross[: int(MAX_LAG_S * RATE)])))


def _explained(aligned: np.ndarray, target: np.ndarray) -> np.ndarray:
    n = len(target)
    size = 1 << (2 * n).bit_length()
    spectrum = np.fft.rfft(aligned, size)
    auto = np.fft.irfft(np.abs(spectrum) ** 2, size)[:TAPS]
    cross = np.fft.irfft(np.fft.rfft(target, size) * np.conj(spectrum), size)[:TAPS]
    lags = np.abs(np.subtract.outer(np.arange(TAPS), np.arange(TAPS)))
    gram = auto[lags] + RIDGE * auto[0] * np.eye(TAPS)
    taps = np.linalg.solve(gram, cross)
    return np.fft.irfft(spectrum * np.fft.rfft(taps, size), size)[:n]
