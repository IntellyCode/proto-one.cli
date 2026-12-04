SENTENCE_MARKS = ".!?"
CLOSERS = "\"'”’)]"
ABBREVIATIONS = frozenset(
    {"e.g.", "i.e.", "etc.", "vs.", "cf.", "approx.", "mr.", "mrs.", "ms.", "dr.", "prof.", "st."}
)


class Sentences:
    """Splits streamed text into complete sentences, trailing whitespace included.

    A sentence closes at `. ! ?`, past any closing quote or bracket, followed by whitespace.
    A newline closes one. The abbreviations in `ABBREVIATIONS` stay inside their sentence.
    The whitespace after a sentence belongs to it. Whitespace that holds a newline and runs to
    the end of the streamed text waits for the next character, so a paragraph break split across
    pieces stays whole.
    """

    def __init__(self):
        self._buffer = ""

    def feed(self, text: str) -> list[str]:
        """Adds `text` and returns the sentences it completes."""
        self._buffer += text
        units: list[str] = []
        start = 0
        index = 0
        while index < len(self._buffer):
            char = self._buffer[index]
            if char in SENTENCE_MARKS:
                end = index + 1
                while end < len(self._buffer) and self._buffer[end] in CLOSERS:
                    end += 1
                if end < len(self._buffer) and self._buffer[end].isspace():
                    if (
                        char != "."
                        or _last_word(self._buffer[start : index + 1]) not in ABBREVIATIONS
                    ):
                        stop = _past_space(self._buffer, end)
                        if _held(self._buffer, end, stop):
                            break
                        units.append(self._buffer[start:stop])
                        start = index = stop
                        continue
            elif char == "\n":
                stop = _past_space(self._buffer, index + 1)
                if _held(self._buffer, index + 1, stop):
                    break
                units.append(self._buffer[start:stop])
                start = index = stop
                continue
            index += 1
        self._buffer = self._buffer[start:]
        return units

    def flush(self) -> list[str]:
        """Returns the unfinished sentence at the end of the stream."""
        text, self._buffer = self._buffer, ""
        return [text] if text.strip() else []


def _past_space(text: str, index: int) -> int:
    while index < len(text) and text[index].isspace():
        index += 1
    return index


def _held(text: str, begin: int, stop: int) -> bool:
    return stop == len(text) and "\n" in text[begin:stop]


def _last_word(text: str) -> str:
    words = text.split()
    return words[-1].lower().lstrip("([\"'“‘") if words else ""
