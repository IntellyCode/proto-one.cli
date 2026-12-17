class EmbedWindow:
    """The part of an utterance the reflex embeds: its first and its last words, `words` in all.

    `cut()` returns the text unchanged when it has no more than `words` words; otherwise it keeps
    the first `words // 2` words and the last `words - words // 2` words.
    """

    def __init__(self, words: int) -> None:
        self._words = words

    def cut(self, text: str) -> str:
        """Returns the window of `text`: the whole text, or its head and its tail."""
        parts = text.split()
        if len(parts) <= self._words:
            return text
        head = self._words // 2
        return " ".join(parts[:head] + parts[len(parts) - (self._words - head) :])
