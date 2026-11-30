from pathlib import Path

import numpy as np

from jarvis.memory.embedder import Embedder

ADDRESS_WEIGHTS = "address_classifier.npz"
PLACEHOLDER = "[NAME]"
PREFIX = "classification: "


class AddressClassifier:
    """Judges whether a heard sentence speaks to the assistant.

    The sentence arrives with every spoken form of the assistant's name replaced by
    `PLACEHOLDER`, so one model serves any name. `probability(text)` embeds `PREFIX + text`
    through the nomic `Embedder` on the calling thread and applies the logistic head stored at
    `path` (`coef` and `intercept`, written by tools/train_address_classifier.py);
    `addressed(text)` compares it with `threshold`.
    """

    def __init__(self, embedder: Embedder, path: Path, threshold: float):
        weights = np.load(path)
        self._coef = weights["coef"].astype(np.float32)
        self._intercept = float(weights["intercept"])
        self._embedder = embedder
        self._threshold = threshold

    def probability(self, text: str) -> float:
        """The probability that `text` speaks to the assistant."""
        vector = self._embedder.embed_texts([PREFIX + text])[0]
        return float(1.0 / (1.0 + np.exp(-(vector @ self._coef + self._intercept))))

    def addressed(self, text: str) -> bool:
        """Whether `text` speaks to the assistant at the configured threshold."""
        return self.probability(text) >= self._threshold
