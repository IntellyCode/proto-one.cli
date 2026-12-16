from typing import Literal

WindowMode = Literal["tail", "head_tail"]


class EmbedWindow:
    """The part of an utterance the reflex embeds: its last words, or its head and its last words.

    `words` is the number of words kept, None keeps the whole utterance. `tail` keeps the last
    `words` words; `head_tail` keeps the first half and the last half. `cut()` returns the text
    unchanged when it has no more than `words` words.
    """

    def __init__(self, words: int | None, mode: WindowMode) -> None:
        self._words = words
        self._mode = mode

    def cut(self, text: str) -> str:
        """Returns the window of `text`: the whole text, its last words or its head and tail."""
        parts = text.split()
        if self._words is None or len(parts) <= self._words:
            return text
        if self._mode == "tail":
            return " ".join(parts[-self._words :])
        head = self._words // 2
        return " ".join(parts[:head] + parts[len(parts) - (self._words - head) :])
