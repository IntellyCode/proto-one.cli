import random
import time
from collections.abc import Callable
from datetime import datetime

import numpy as np
from loguru import logger

from jarvis.contracts import Opener
from jarvis.memory.text_embedder import TextEmbedder
from jarvis.reflex.reflex_features import ReflexFeatures
from jarvis.reflex.reflex_head import ReflexHead
from jarvis.reflex.reflex_input import ReflexInput
from jarvis.reflex.reflex_phrases import SPEAKING_FAMILIES, ReflexPhrases

LANGUAGE = "en"
GATE_LABELS = ["silence", "speak"]
SPEAK = 1
GATE_THRESHOLD = 0.928
"""The speak probability at which the gate head opens a reply: the lowest, in thousandths, that
keeps false openers on the real silence turns at or under 5% in cross-validation by conversation
(`python -m tools.train_reflex` prints the table)."""

CLASS_THRESHOLD = 0.4
"""The class head's probability at which its phrase plays; below it the family fallback plays."""


class Reflex:
    """Picks the content-free opener of a reply from the owner's words, in two stages.

    `opener(text, previous_line, utterance_id)` has `ReflexInput` cut the previous line and `text`
    into embedding texts and embeds them in one awaited `TextEmbedder.embed` call on the embedder's
    worker thread: the previous line first when there is one, then the owner's sentence segments.
    `ReflexFeatures` turns the vectors into the one vector both heads read. The gate head returns
    the probability that the utterance speaks; below `gate_threshold` the reflex is silent.
    Otherwise the class head's probabilities over the speaking classes are renormalised, and the
    top class plays a phrase of the preset for the hour `clock()` reads and for the word count of
    `text` when its probability reaches `class_threshold`. Below it, the fallback phrase of the
    speaking family with the highest summed probability plays. Each call logs one DEBUG line with
    the utterance id, the judged text, the previous line of the assistant, gate probability,
    class, class probability, outcome and duration. `texts()` returns every phrase and fallback.
    """

    def __init__(
        self,
        embedder: TextEmbedder,
        gate: ReflexHead,
        head: ReflexHead,
        input: ReflexInput,
        features: ReflexFeatures,
        phrases: ReflexPhrases,
        clock: Callable[[], datetime],
        gate_threshold: float,
        class_threshold: float,
        rng: random.Random,
    ) -> None:
        if gate.labels != GATE_LABELS:
            raise ValueError(f"The reflex gate's labels must be {GATE_LABELS}, not {gate.labels}")
        missing = [label for label in head.labels if label not in phrases.labels]
        if missing:
            raise ValueError(f"The reflex head's classes {missing} have no entry in the preset")
        self._embedder = embedder
        self._gate = gate
        self._head = head
        self._input = input
        self._features = features
        self._phrases = phrases
        self._clock = clock
        self._gate_threshold = gate_threshold
        self._class_threshold = class_threshold
        self._rng = rng
        self._speaking = [label for label in head.labels if label not in phrases.silent]
        self._speaking_index = [head.labels.index(label) for label in self._speaking]

    async def opener(
        self, text: str, previous_line: str | None, utterance_id: str
    ) -> Opener | None:
        """Returns the opener for the owner's words `text` of `utterance_id`, or None.

        `previous_line` is the assistant's previous line of the conversation, or None. It is an
        input of the heads and is logged with each judgement.
        """
        started = time.perf_counter()
        words = len(text.split())
        segments = self._input.segments(previous_line, text)
        texts = list(segments.user)
        if segments.previous is not None:
            texts.insert(0, segments.previous)
        vectors = await self._embedder.embed(texts)
        has_previous = segments.previous is not None
        vector = self._features.vector(vectors[0] if has_previous else None, vectors[has_previous:])
        speak = float(self._gate.probabilities(vector)[SPEAK])
        label, probability, phrase = None, None, None
        if speak >= self._gate_threshold:
            label, probability, phrase = self._class_phrase(vector, words)
        logger.debug(
            "Reflex: utt={} text={!r} prev={!r} speak={:.3f} class={} p={} "
            "phrase={!r} took_s={:.3f}",
            utterance_id,
            text,
            previous_line,
            speak,
            label,
            None if probability is None else f"{probability:.3f}",
            phrase,
            time.perf_counter() - started,
        )
        if phrase is None:
            return None
        return Opener(text=phrase, label=label, probability=probability)

    def _class_phrase(self, vector: np.ndarray, words: int) -> tuple[str, float, str | None]:
        """Returns the top speaking class, its renormalised probability and its phrase or None."""
        probabilities = self._head.probabilities(vector)
        weights = probabilities[self._speaking_index] / probabilities[self._speaking_index].sum()
        best = int(weights.argmax())
        label, probability = self._speaking[best], float(weights[best])
        if probability >= self._class_threshold:
            phrase = self._phrases.draw(label, self._clock().hour, LANGUAGE, words, self._rng)
            return label, probability, phrase
        return label, probability, self._phrases.fallback(self._leading_family(weights))

    def _leading_family(self, weights: np.ndarray) -> str:
        """Returns the speaking family whose classes hold the highest summed probability."""
        totals = {family: 0.0 for family in SPEAKING_FAMILIES}
        for label, weight in zip(self._speaking, weights, strict=True):
            totals[self._phrases.family_of(label)] += float(weight)
        return max(totals, key=totals.get)

    def texts(self) -> list[str]:
        """Returns every phrase and fallback of the preset, once each."""
        return list(dict.fromkeys(self._phrases.templates()))
