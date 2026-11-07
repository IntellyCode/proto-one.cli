import math
from collections import deque

import numpy as np

from jarvis.audio.mic_stream import BLOCK_SIZE, SAMPLE_RATE


class UtteranceBuffer:
    """A pre-roll ring of the latest blocks plus the audio of the open utterance at 16 kHz.

    `begin` opens an utterance that starts with the last `pre_roll_ms` of audio; `start_ts` is the
    wall-clock time of its first sample.
    """

    def __init__(self, pre_roll_ms: int):
        self._pre_roll_samples = pre_roll_ms * SAMPLE_RATE // 1000
        self._ring: deque[tuple[np.ndarray, float]] = deque(
            maxlen=math.ceil(self._pre_roll_samples / BLOCK_SIZE)
        )
        self._blocks: list[np.ndarray] = []
        self.utterance_id: str | None = None
        self.start_ts = 0.0

    def push(self, block: np.ndarray, ts: float):
        """Appends `block`, whose first sample is at `ts`, to the ring and the open utterance."""
        self._ring.append((block, ts))
        if self.utterance_id is not None:
            self._blocks.append(block)

    def begin(self, utterance_id: str):
        """Opens utterance `utterance_id` with the pre-roll as its first audio."""
        pre_roll = np.concatenate([block for block, _ in self._ring])[-self._pre_roll_samples :]
        last_block, last_ts = self._ring[-1]
        self.start_ts = last_ts + (len(last_block) - len(pre_roll)) / SAMPLE_RATE
        self._blocks = [pre_roll]
        self.utterance_id = utterance_id

    def audio(self, seconds: float | None = None) -> np.ndarray:
        """Returns the open utterance, or its last `seconds`, as float32 samples."""
        if not self._blocks:
            return np.zeros(0, dtype=np.float32)
        audio = np.concatenate(self._blocks)
        if seconds is None:
            return audio
        return audio[-round(seconds * SAMPLE_RATE) :]

    def clear(self):
        """Closes the open utterance and drops its audio; the pre-roll ring stays."""
        self._blocks = []
        self.utterance_id = None
