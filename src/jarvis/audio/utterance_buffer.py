from collections import deque

import numpy as np

from jarvis.audio.mic_stream import SAMPLE_RATE

PRE_ROLL_MS = 300
"""The audio before the speech onset that opens an utterance, in milliseconds."""

RING_S = 20.0
"""The latest audio the ring keeps, in seconds, which a name heard while muted reaches into."""


class UtteranceBuffer:
    """A timestamped ring of the latest audio plus the audio of the open utterance at 16 kHz.

    `push` appends a block whose first sample is at `ts` and drops blocks whose end lies more
    than `window_s` behind the newest block. `slice(start_s)` returns the retained audio from
    `start_s` on; `first_ts` is the wall-clock time of the oldest retained sample. `begin` opens
    an utterance that starts with the last `pre_roll_ms` of audio;
    `start_ts` is the wall-clock time of its first sample. `between` cuts the open utterance by
    wall-clock time. `audio()` returns a view of the open utterance, which lives in one array
    that grows by doubling as blocks arrive; callers treat every returned array as read-only.
    """

    def __init__(self, pre_roll_ms: int = PRE_ROLL_MS, window_s: float = RING_S):
        self._pre_roll_samples = pre_roll_ms * SAMPLE_RATE // 1000
        self._window_s = window_s
        self._ring: deque[tuple[np.ndarray, float]] = deque()
        self._blocks: list[np.ndarray] = []
        self._audio = np.zeros(0, dtype=np.float32)
        self._capacity = 0
        self._filled = 0
        self.utterance_id: str | None = None
        self.start_ts = 0.0

    def push(self, block: np.ndarray, ts: float):
        """Appends `block`, whose first sample is at `ts`, to the ring and the open utterance."""
        self._ring.append((block, ts))
        horizon = ts + len(block) / SAMPLE_RATE - self._window_s
        while self._ring:
            first, first_ts = self._ring[0]
            if first_ts + len(first) / SAMPLE_RATE > horizon:
                break
            self._ring.popleft()
        if self.utterance_id is not None:
            self._blocks.append(block)
            self._append(block)

    @property
    def first_ts(self) -> float | None:
        """The wall-clock time of the oldest retained sample, or None when the ring is empty."""
        return self._ring[0][1] if self._ring else None

    def begin(self, utterance_id: str):
        """Opens utterance `utterance_id` with the pre-roll as its first audio."""
        pre_roll = np.concatenate([block for block, _ in self._ring])[-self._pre_roll_samples :]
        last_block, last_ts = self._ring[-1]
        self.start_ts = last_ts + (len(last_block) - len(pre_roll)) / SAMPLE_RATE
        self._blocks = [pre_roll]
        self._reset_audio(pre_roll)
        self.utterance_id = utterance_id

    def reopen(self, utterance_id: str, audio: np.ndarray, start_ts: float):
        """Opens utterance `utterance_id` with `audio`, whose first sample is at `start_ts`."""
        self._blocks = [audio]
        self._reset_audio(audio)
        self.utterance_id = utterance_id
        self.start_ts = start_ts

    def slice(self, start_s: float) -> np.ndarray:
        """Returns the retained audio from `start_s` on as float32 samples."""
        parts = [
            block[max(0, round((start_s - ts) * SAMPLE_RATE)) :]
            for block, ts in self._ring
            if ts + len(block) / SAMPLE_RATE > start_s
        ]
        if not parts:
            return np.zeros(0, dtype=np.float32)
        return np.concatenate(parts)

    def between(self, start_ts: float, end_ts: float) -> np.ndarray:
        """Returns the open utterance's audio from `start_ts` to `end_ts` as float32 samples."""
        start = round((start_ts - self.start_ts) * SAMPLE_RATE)
        return self.audio()[start : round((end_ts - self.start_ts) * SAMPLE_RATE)]

    def audio(self) -> np.ndarray:
        """Returns a read-only view of the open utterance as float32."""
        return self._audio[: self._filled]

    def clear(self):
        """Closes the open utterance and drops its audio; the pre-roll ring stays."""
        self._blocks = []
        self._reset_audio(np.zeros(0, dtype=np.float32))
        self.utterance_id = None

    def _reset_audio(self, audio: np.ndarray):
        """Starts the growing array with `audio` and room to double."""
        self._capacity = max(len(audio), 1)
        self._audio = np.empty(self._capacity, dtype=np.float32)
        self._audio[: len(audio)] = audio
        self._filled = len(audio)

    def _append(self, block: np.ndarray):
        """Writes `block` into the unfilled tail, doubling the array when it is full."""
        need = self._filled + len(block)
        if need > self._capacity:
            capacity = max(need, self._capacity * 2, 1)
            grown = np.empty(capacity, dtype=np.float32)
            grown[: self._filled] = self._audio[: self._filled]
            self._audio = grown
            self._capacity = capacity
        self._audio[self._filled : need] = block
        self._filled = need
