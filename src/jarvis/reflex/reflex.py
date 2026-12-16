import random
import time
from collections.abc import Callable
from datetime import datetime

from loguru import logger

from jarvis.contracts import Opener
from jarvis.memory.embedder import CLASSIFICATION, Embedder
from jarvis.reflex.reflex_head import ReflexHead
from jarvis.reflex.reflex_phrases import ReflexPhrases

SILENCE = "silence"
LANGUAGE = "en"


class Reflex:
    """Picks the content-free opener of a reply from the owner's words.

    `opener(text, utterance_id)` embeds `CLASSIFICATION` and the words through the `Embedder` on
    the calling thread and asks the head for a class. A class other than `silence` whose
    probability reaches `threshold` draws a phrase of the preset for the hour `clock()` reads and
    for the word count of `text`. Each call logs one DEBUG line with the utterance id and the
    judged text, class, probability, outcome and duration. `texts()` returns every phrase.
    """

    def __init__(
        self,
        embedder: Embedder,
        head: ReflexHead,
        phrases: ReflexPhrases,
        clock: Callable[[], datetime],
        threshold: float,
        rng: random.Random,
    ) -> None:
        self._embedder = embedder
        self._head = head
        self._phrases = phrases
        self._clock = clock
        self._threshold = threshold
        self._rng = rng

    def opener(self, text: str, utterance_id: str) -> Opener | None:
        """Returns the opener for the owner's words `text` of `utterance_id`, or None."""
        started = time.perf_counter()
        vector = self._embedder.embed_texts([CLASSIFICATION + text])[0]
        label, probability = self._head.predict(vector)
        phrase = None
        if label != SILENCE and probability >= self._threshold:
            phrase = self._phrases.draw(
                label, self._clock().hour, LANGUAGE, len(text.split()), self._rng
            )
        logger.debug(
            "Reflex: utt={} text={!r} class={} p={:.3f} fired={} phrase={!r} took_s={:.3f}",
            utterance_id,
            text,
            label,
            probability,
            phrase is not None,
            phrase,
            time.perf_counter() - started,
        )
        return None if phrase is None else Opener(text=phrase, label=label, probability=probability)

    def texts(self) -> list[str]:
        """Returns every phrase of the preset, once each."""
        return list(dict.fromkeys(self._phrases.templates()))
