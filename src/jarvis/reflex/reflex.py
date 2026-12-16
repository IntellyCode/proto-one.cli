import random
import time
from collections.abc import Callable
from datetime import datetime

from loguru import logger

from jarvis.contracts import Opener
from jarvis.memory.embedder import CLASSIFICATION, Embedder
from jarvis.reflex.embed_window import EmbedWindow
from jarvis.reflex.reflex_head import ReflexHead
from jarvis.reflex.reflex_phrases import ReflexPhrases

LANGUAGE = "en"


class Reflex:
    """Picks the content-free opener of a reply from the owner's words.

    `opener(text, utterance_id)` embeds `CLASSIFICATION` and the window of `text` through the
    `Embedder` on the calling thread and asks the head for a class of the utterance's word count.
    A class whose probability reaches `threshold` draws a phrase of the preset for the hour
    `clock()` reads and for the word count of `text`; a class without phrases draws none. Each
    call logs one DEBUG line with the utterance id and the judged text, class, probability,
    outcome and duration. `texts()` returns every phrase.
    """

    def __init__(
        self,
        embedder: Embedder,
        head: ReflexHead,
        window: EmbedWindow,
        phrases: ReflexPhrases,
        clock: Callable[[], datetime],
        threshold: float,
        rng: random.Random,
    ) -> None:
        missing = [label for label in head.labels if label not in phrases.labels]
        if missing:
            raise ValueError(f"The reflex head's classes {missing} have no entry in the preset")
        self._embedder = embedder
        self._head = head
        self._window = window
        self._phrases = phrases
        self._clock = clock
        self._threshold = threshold
        self._rng = rng

    def opener(self, text: str, utterance_id: str) -> Opener | None:
        """Returns the opener for the owner's words `text` of `utterance_id`, or None."""
        started = time.perf_counter()
        words = len(text.split())
        vector = self._embedder.embed_texts([CLASSIFICATION + self._window.cut(text)])[0]
        label, probability = self._head.predict(vector, words)
        phrase = None
        if probability >= self._threshold:
            phrase = self._phrases.draw(label, self._clock().hour, LANGUAGE, words, self._rng)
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
