"""Audio that carries words: each word is one signal level, in the microphone and the speaker."""

import numpy as np

BASE, STEP = 0.2, 0.001


class Voices:
    """The vocabulary both directions share."""

    def __init__(self):
        self.words: list[str] = []
        self.misheard: dict[str, str] = {}
        self.unsure: set[str] = set()
        self.fillers: set[str] = set()

    def mishear(self, word: str, as_: str):
        """Has `word` read as `as_` until a further sound follows a silence after it."""
        self.misheard[word] = as_

    def level(self, word: str) -> float:
        """The signal level of `word`, assigned on first use."""
        if word not in self.words:
            self.words.append(word)
        return BASE + STEP * (self.words.index(word) + 1)

    def codes(self, audio: np.ndarray) -> np.ndarray:
        """The word number of each sample, 0 between words."""
        audio = np.asarray(audio, np.float32).ravel()
        return np.where(audio > BASE + STEP / 2, np.round((audio - BASE) / STEP), 0).astype(int)

    def runs(self, codes: np.ndarray):
        """Yields `(word, first sample, length)` for each run of one word."""
        edges = np.flatnonzero(np.diff(codes, prepend=0))
        for start, end in zip(edges, [*edges, len(codes)][1:], strict=True):
            if 0 < codes[start] <= len(self.words):
                yield self.words[codes[start] - 1], start, end - start
