from pathlib import Path

import numpy as np
from loguru import logger

from jarvis.memory.embedder import CLASSIFICATION
from jarvis.memory.text_embedder import TextEmbedder

PLACEHOLDER = "[NAME]"
PREFIX = CLASSIFICATION
SENTENCE_MARKS = ".!?"
WEIGHTS = Path(__file__).with_suffix(".npz")
WORDS_BEFORE = 12
WORDS_AFTER = 8


def window(text: str) -> str:
    """The words of `text` around its placeholders, the whole text when it holds none.

    The window runs from `WORDS_BEFORE` words before the first `PLACEHOLDER` to `WORDS_AFTER`
    words after the last.
    """
    words = text.split()
    found = [index for index, word in enumerate(words) if word.startswith(PLACEHOLDER)]
    if not found:
        return text
    return " ".join(words[max(0, found[0] - WORDS_BEFORE) : found[-1] + WORDS_AFTER + 1])


def features(text: str) -> np.ndarray:
    """The punctuation around `PLACEHOLDER` in `text`, as six indicators.

    Each indicator is 1.0 when any placeholder in `text` has the property: a comma directly
    after it, a sentence mark directly after it, a sentence mark or the start of the text
    directly before it, a comma directly before it, the end of the text after it, the start of
    the text before it.
    """
    words = text.split()
    found = np.zeros(6, dtype=np.float32)
    for index, word in enumerate(words):
        if not word.startswith(PLACEHOLDER):
            continue
        after = word[len(PLACEHOLDER) : len(PLACEHOLDER) + 1]
        before = words[index - 1][-1:] if index else "."
        found = np.maximum(
            found,
            [
                after == ",",
                after != "" and after in SENTENCE_MARKS,
                before in SENTENCE_MARKS,
                before == ",",
                index + 1 == len(words),
                index == 0,
            ],
        )
    return found


THRESHOLD = 0.5
"""The probability of the trained head at which a sentence holding the name speaks to it."""


class AddressClassifier:
    """Judges whether a heard or typed sentence speaks to the assistant.

    The sentence arrives with every spoken form of the assistant's name replaced by
    `PLACEHOLDER`, so one model serves any name. `probability(text)` cuts `text` to its
    `window`, embeds `PREFIX` and the window through `Embedder.embed_texts`, which waits for the
    embedder's worker thread, appends the window's `features` and applies the logistic head stored
    at `path` (`coef` and `intercept`, written by tools/train_address_classifier.py; `WEIGHTS`
    ships in the repository); `addressed(text)` compares it with `threshold`.
    """

    def __init__(self, embedder: TextEmbedder, path: Path, threshold: float = THRESHOLD):
        weights = np.load(path)
        self._coef = weights["coef"].astype(np.float32)
        self._intercept = float(weights["intercept"])
        self._embedder = embedder
        self._threshold = threshold

    def probability(self, text: str) -> float:
        """The probability that `text` speaks to the assistant."""
        words = window(text)
        vector = np.concatenate([self._embedder.embed_texts([PREFIX + words])[0], features(words)])
        return float(1.0 / (1.0 + np.exp(-(vector @ self._coef + self._intercept))))

    def addressed(self, text: str) -> bool:
        """Whether `text` speaks to the assistant at the configured threshold.

        The verdict logs one DEBUG line with the probability, the threshold and the verdict.
        """
        probability = self.probability(text)
        addressed = probability >= self._threshold
        logger.debug(
            "Address classifier: p={:.3f} threshold={:.2f} addressed={}",
            probability,
            self._threshold,
            addressed,
        )
        return addressed
