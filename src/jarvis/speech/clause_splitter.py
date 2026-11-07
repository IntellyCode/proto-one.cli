import re

SENTENCE_END = ".!?;:"
ABBREVIATIONS = frozenset(
    {"e.g.", "i.e.", "etc.", "vs.", "cf.", "approx.", "mr.", "mrs.", "ms.", "dr.", "prof.", "st."}
)
PRONOUNS_I = frozenset({"I", "I'm", "I'll", "I've", "I'd"})
FENCE = re.compile(r"^\s*```")
LIST_MARKER = re.compile(r"^\s*(?:[-*+>]|#+|\d+[.)])\s+")
LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")
EMPHASIS = re.compile(r"[*`]|~~|(?<!\w)_+|_+(?!\w)")
TABLE_BAR = re.compile(r"\|")
HUMOUR_TAG = re.compile(r"⟨h:\w+⟩")
LAST_SPACE = re.compile(r"\s(?=\S*$)")
NEXT_WORD = re.compile(r"\s+(\S+)\s")


class ClauseSplitter:
    """Splits a streamed reply into speakable clauses.

    The first clause of a reply closes at a comma followed by whitespace once it holds
    `min_words` words, unless the words on both sides of the comma are capitalised, as in a title
    or a list of names; `I`, `I'm`, `I'll`, `I've` and `I'd` count as lowercase. The comma
    decision waits for the word after the comma. The first clause also closes after its last
    complete word once it stays open for `deadline_s` while deltas keep arriving. Every clause
    closes at a newline and at `. ! ? ; :` followed by whitespace. Decimals such as "3.2", the
    abbreviations in `ABBREVIATIONS` and numbered list markers stay inside their clause. Each
    clause is returned as its spoken copy: humour tags `⟨h:<type>⟩`, code fence lines, list
    markers, heading marks, emphasis symbols, table bars and link targets are removed, and
    whitespace is collapsed; a clause left without a letter or digit, such as a table rule or a
    horizontal rule, is dropped.
    """

    def __init__(self, min_words: int, deadline_s: float):
        self._min_words = min_words
        self._deadline_s = deadline_s
        self._buffer = ""
        self._opened_ts = 0.0
        self._first = True

    def feed(self, delta: str, now: float) -> list[str]:
        """Adds a text delta and returns the clauses it closes.

        Args:
            delta: The next piece of the streamed reply.
            now: The arrival time of `delta` in seconds, from a monotonic clock.

        Returns:
            The spoken copies of the closed clauses, in order.
        """
        was_open = bool(self._buffer.strip())
        self._buffer += delta
        clauses = self._split()
        if clauses or not was_open:
            self._opened_ts = now
        if self._first and self._buffer.strip() and now - self._opened_ts >= self._deadline_s:
            match = LAST_SPACE.search(self._buffer)
            if match is not None and self._buffer[: match.start()].strip():
                clauses.append(self._buffer[: match.start()])
                self._buffer = self._buffer[match.end() :]
                self._opened_ts = now
                self._first = not _spoken(clauses[-1])
        return [clause for clause in map(_spoken, clauses) if clause]

    def flush(self) -> list[str]:
        """Closes the open clause at the end of the stream and returns it when it is speakable."""
        clause = _spoken(self._buffer)
        self._buffer = ""
        return [clause] if clause else []

    def _split(self) -> list[str]:
        clauses = []
        start = 0
        for i, char in enumerate(self._buffer):
            followed_by_space = self._buffer[i + 1 : i + 2].isspace()
            if char == "," and followed_by_space and self._first:
                match = NEXT_WORD.match(self._buffer, i + 1)
                if match is None:
                    break
                closes = self._comma_closes(self._buffer[start : i + 1], match.group(1))
            else:
                closes = char == "\n" or (
                    followed_by_space and _ends_sentence(self._buffer[start : i + 1])
                )
            if closes:
                clauses.append(self._buffer[start : i + 1])
                start = i + 1
                self._first = self._first and not _spoken(clauses[-1])
        self._buffer = self._buffer[start:]
        return clauses

    def _comma_closes(self, text: str, next_word: str) -> bool:
        words = HUMOUR_TAG.sub(" ", text).split()
        title = _capitalised(words[-1]) and _capitalised(next_word)
        return len(words) >= self._min_words and not title


def _ends_sentence(text: str) -> bool:
    if text[-1] not in SENTENCE_END:
        return False
    words = text.split()
    last = words[-1].lower().lstrip("([\"'")
    is_list_marker = len(words) == 1 and last[:-1].isdigit()
    return last not in ABBREVIATIONS and not is_list_marker


def _capitalised(word: str) -> bool:
    word = HUMOUR_TAG.sub("", word).strip("([\"'“‘,").replace("’", "'")
    return word[:1].isupper() and word not in PRONOUNS_I


def _spoken(text: str) -> str:
    if FENCE.match(text):
        return ""
    text = HUMOUR_TAG.sub("", text)
    text = LIST_MARKER.sub("", text)
    text = LINK.sub(r"\1", text)
    text = EMPHASIS.sub("", text)
    text = TABLE_BAR.sub(" ", text)
    text = " ".join(text.split())
    return text if any(char.isalnum() for char in text) else ""
