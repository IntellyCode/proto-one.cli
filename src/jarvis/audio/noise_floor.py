from collections import deque

import numpy as np

from jarvis.audio.levels import SILENCE_DBFS
from jarvis.audio.mic_stream import BLOCK_SIZE, SAMPLE_RATE


class NoiseFloor:
    """The room's background level, by minimum statistics over the latest microphone blocks.

    `add` keeps the dBFS level of one block, and the window holds the blocks of the last
    `window_s` seconds. `level` is the `percentile` of the window's levels, and `SILENCE_DBFS`
    while the window is empty.
    """

    def __init__(self, window_s: float, percentile: float):
        self._levels: deque[float] = deque(maxlen=round(window_s * SAMPLE_RATE / BLOCK_SIZE))
        self._percentile = percentile

    def add(self, level: float):
        """Keeps the dBFS `level` of one block."""
        self._levels.append(level)

    @property
    def level(self) -> float:
        """The background level in dBFS."""
        if not self._levels:
            return SILENCE_DBFS
        return float(np.percentile(self._levels, self._percentile))
