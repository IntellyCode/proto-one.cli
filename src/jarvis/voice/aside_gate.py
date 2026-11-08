import re

from jarvis.config.voice_config import VoiceConfig

SENTENCE_END = re.compile(r"[.!?]\s")


class AsideGate:
    """Which thinking of one turn the next aside is phrased from.

    Thinking text accumulates as it streams. An excerpt is due over the thinking since the
    previous request, up to its last complete sentence, once that holds at least `excerpt_words`
    words, up to `max_asides` requests per turn. The excerpt is the last `excerpt_chars`
    characters of that thinking.
    """

    def __init__(self, config: VoiceConfig):
        self._config = config
        self._text = ""
        self._cursor = 0
        self._count = 0

    def add(self, text: str):
        """Appends one streamed piece of thinking text."""
        self._text += text

    def take(self, first: bool = False) -> str | None:
        """Returns the excerpt to phrase and marks it requested, or None when none is due.

        `first` takes the thinking that has arrived once it holds the validator's minimum words,
        without a sentence boundary or the `excerpt_words` minimum; later takes read whole
        sentences of at least `excerpt_words` words.
        """
        config = self._config
        if self._count >= config.max_asides:
            return None
        ends = list(SENTENCE_END.finditer(self._text, self._cursor))
        if first:
            end = ends[-1].end() if ends else len(self._text)
        elif ends:
            end = ends[-1].end()
        else:
            return None
        window = self._text[self._cursor : end].strip()
        needed = config.min_words if first else config.excerpt_words
        if len(window.split()) < needed:
            return None
        self._cursor = end
        self._count += 1
        return window[-config.excerpt_chars :]
