import threading

import numpy as np
import soxr

PLAY_RATE = 24_000
RATE = 16_000
REFERENCE_S = 2.0
JOIN_SAMPLES = 240
MARGIN = 48


class PlaybackReference:
    """The samples Jarvis played, kept at 24 kHz and placed on PortAudio's stream time.

    `write(block24k, dac_time)` places a played 24 kHz block at `dac_time`, the stream time its
    first sample reaches the speaker (`outputBufferDacTime`). A block that starts within
    `JOIN_SAMPLES` of where the previous one ended continues it; a later start leaves zeros in
    the gap and an earlier start overwrites the samples placed there. `read(adc_time, frames)`
    returns the `frames` samples played from `adc_time` on, resampled to 16 kHz mono float32 over
    a span widened by `MARGIN` samples each side, with zeros for any span nothing was played in
    or that left the ring. The ring holds `REFERENCE_S` seconds. `write` runs on the output
    thread and `read` on the input thread; a lock guards the ring.
    """

    def __init__(self):
        self._lock = threading.Lock()
        self._size = round(REFERENCE_S * PLAY_RATE)
        self._ring = np.zeros(self._size, np.float32)
        self._origin: float | None = None
        self._end = 0

    def write(self, block24k: np.ndarray, dac_time: float):
        """Places a played block at the stream time it reached the speaker."""
        samples = block24k.astype(np.float32)
        with self._lock:
            if self._origin is None:
                self._origin = dac_time
            start = round((dac_time - self._origin) * PLAY_RATE)
            if abs(start - self._end) <= JOIN_SAMPLES:
                start = self._end
            if start > self._end:
                self._fill(self._end, np.zeros(min(start - self._end, self._size), np.float32))
            self._fill(start, samples)
            self._end = start + len(samples)

    def read(self, adc_time: float, frames: int) -> np.ndarray:
        """Returns the `frames` 16 kHz samples played from `adc_time` on, zeros where silent."""
        span = round(frames * PLAY_RATE / RATE)
        with self._lock:
            if self._origin is None:
                return np.zeros(frames, np.float32)
            start = round((adc_time - self._origin) * PLAY_RATE) - MARGIN
            wide = np.zeros(span + 2 * MARGIN, np.float32)
            low = max(start, self._end - self._size, 0)
            high = min(start + len(wide), self._end)
            if low < high:
                wide[low - start : high - start] = self._ring[np.arange(low, high) % self._size]
        if not wide.any():
            return np.zeros(frames, np.float32)
        resampled = soxr.resample(wide, PLAY_RATE, RATE)
        first = round(MARGIN * RATE / PLAY_RATE)
        out = np.zeros(frames, np.float32)
        piece = resampled[first : first + frames]
        out[: len(piece)] = piece
        return out

    def _fill(self, start: int, samples: np.ndarray):
        if len(samples) > self._size:
            start += len(samples) - self._size
            samples = samples[-self._size :]
        self._ring[np.arange(start, start + len(samples)) % self._size] = samples
