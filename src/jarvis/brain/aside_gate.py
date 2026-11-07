import re

from jarvis.config.narrator_config import NarratorConfig

SENTENCE_END = re.compile(r"[.!?]\s")


class AsideGate:
    """Which thinking of one turn the next aside is phrased from.

    Thinking text accumulates as it streams. An excerpt is due over the thinking since the
    previous request, up to its last complete sentence, once that holds at least `excerpt_words`
    words, up to `max_asides` requests per turn. The excerpt is the last `excerpt_chars`
    characters of that thinking. `deltas` and `chars` count what streamed.
    """

    def __init__(self, config: NarratorConfig):
        self._config = config
        self._text = ""
        self._cursor = 0
        self._count = 0
        self.deltas = 0

    @property
    def chars(self) -> int:
        """The number of thinking characters streamed."""
        return len(self._text)

    def add(self, text: str):
        """Appends one streamed piece of thinking text."""
        self._text += text
        self.deltas += 1

    def take(self) -> str | None:
        """Returns the excerpt to phrase and marks it requested, or None when none is due."""
        config = self._config
        if self._count >= config.max_asides:
            return None
        ends = list(SENTENCE_END.finditer(self._text, self._cursor))
        if not ends:
            return None
        end = ends[-1].end()
        window = self._text[self._cursor : end].strip()
        if len(window.split()) < config.excerpt_words:
            return None
        self._cursor = end
        self._count += 1
        return window[-config.excerpt_chars :]
