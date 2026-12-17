import re

from jarvis.memory.embedder import CLASSIFICATION
from jarvis.reflex.embed_window import EmbedWindow
from jarvis.reflex.reflex_segments import ReflexSegments

PREV_WORDS = 60
LONG_SENTENCE_WORDS = 40
CHUNK_WORDS = 25
MAX_SEGMENTS = 8
FIRST_SEGMENTS = 2
SENTENCE_END = re.compile(r"(?<=[.?!])\s+")


class ReflexInput:
    """Turns the assistant's previous line and the owner's words into the texts Gemma embeds.

    Every whole-word, case-insensitive occurrence of an alias in either text becomes `name`. The
    previous line contributes its last `PREV_WORDS` words. The owner's text is cut to its window
    (`EmbedWindow(350)`) and split at `.`, `?` and `!`; a sentence over
    `LONG_SENTENCE_WORDS` words is cut into `CHUNK_WORDS`-word chunks, and beyond `MAX_SEGMENTS`
    segments the first `FIRST_SEGMENTS` and the last remaining ones are kept. Every embedding text
    carries the `CLASSIFICATION` prefix.
    """

    def __init__(self, name: str, aliases: list[str]) -> None:
        self._name = name
        self._window = EmbedWindow(350)
        names = sorted({name, *aliases}, key=len, reverse=True)
        self._alias = re.compile(r"\b(?:" + "|".join(map(re.escape, names)) + r")\b", re.IGNORECASE)

    def segments(self, previous_line: str | None, text: str) -> ReflexSegments:
        """Returns the embedding texts of the previous line and of the owner's sentences."""
        text = self._alias.sub(self._name, text)
        previous = None
        if previous_line is not None and previous_line.strip():
            tail = " ".join(self._alias.sub(self._name, previous_line).split()[-PREV_WORDS:])
            previous = CLASSIFICATION + tail
        return ReflexSegments(previous=previous, user=self._user_segments(text))

    def _user_segments(self, text: str) -> list[str]:
        segments: list[str] = []
        for sentence in SENTENCE_END.split(self._window.cut(text).strip()):
            words = sentence.split()
            if len(words) > LONG_SENTENCE_WORDS:
                segments += [
                    " ".join(words[i : i + CHUNK_WORDS]) for i in range(0, len(words), CHUNK_WORDS)
                ]
            elif words:
                segments.append(sentence)
        if not segments:
            segments = [""]
        if len(segments) > MAX_SEGMENTS:
            segments = segments[:FIRST_SEGMENTS] + segments[FIRST_SEGMENTS - MAX_SEGMENTS :]
        return [CLASSIFICATION + segment for segment in segments]
