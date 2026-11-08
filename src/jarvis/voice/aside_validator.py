import re

from jarvis.turns.spoken_line_rules import (
    CONCLUSIONS,
    NUMBERS,
    PROCESS,
    THIRD_PERSON,
    WORD,
    SelfReferenceCheck,
    opens_with_verdict,
    words,
)

FORBIDDEN_CHARS = re.compile(r"[\d=+^/*<>|\\%$€£∫∑√∞≈≠≤≥±×÷∂∇Ͱ-Ͽ\[\]{}_#@&~`]")
VERDICTS = frozenset({"yes", "no", "nope", "correct", "wrong"})
MATH_WORDS = frozenset(
    {"squared", "cubed", "plus", "minus", "percent", "pi", "alpha", "beta", "gamma", "epsilon",
     "theta", "lambda", "mu", "sigma", "rho", "tau", "phi", "psi", "omega"}
)
TURN_WORDS = frozenset({"question", "questions", "greeting", "asked", "asks", "asking"})
INTERNALS = re.compile(r"\b(notes|summary|excerpt)\b", re.IGNORECASE)
CLAUSE_END = re.compile(r"\s*(?:[,;:.!?]|\s[—–-]\s)")
MODELS = re.compile(r"\b(haiku|sonnet|opus|claude)\b", re.IGNORECASE)
STOP_WORDS = frozenset(
    {"a", "an", "the", "and", "or", "of", "to", "in", "on", "for", "is", "it", "i'm", "i", "now",
     "hm", "well", "right", "here", "there", "this", "that", "with", "about", "how", "what"}
)


class AsideValidator:
    """Checks that a spoken aside begins Jarvis's thought on the subject, and only that.

    An aside holds `min_words` to `max_words` words; a hyphenated word counts once. It speaks of
    the owner's subject, to the owner. It is rejected when it holds a digit, a symbol, a Greek
    letter or markup, a spelled number, operation or Greek letter name ("two", "half", "dozen",
    "squared", "sigma"), a conclusion marker ("the answer is", "turns out", "therefore", ...), a
    verdict word (yes, no, correct, wrong), an opening hedged verdict ("mostly", "partly",
    "because"), a third-person reference to the owner (he, his, her,
    the owner's name), a word about the turn itself (question, greeting, asked), a report on its
    own process ("a careful moment", "this one", "let me think"), a model name, a name of
    Jarvis's internals, or more than half of its content words in common with a line already
    spoken. A request for more time is checked for its length, symbols, operation names,
    third-person references, process reports, model names and internals.
    """

    def __init__(self, min_words: int, max_words: int, owner: str):
        self._min_words = min_words
        self._max_words = max_words
        self._owner = frozenset(WORD.findall(owner.lower()))
        self._check = SelfReferenceCheck()

    def valid(self, text: str, spoken: list[str]) -> bool:
        """Returns whether `text` may be spoken after the lines in `spoken`."""
        text, words = _words(text)
        return self._min_words <= len(words) <= self._max_words and self._fit(text, words, spoken)

    def speakable(self, text: str, spoken: list[str]) -> str | None:
        """Returns `text` as it may be spoken after `spoken`, or None.

        A text that passes every rule but its length gives its first clause, cut at a comma,
        semicolon, colon, dash or sentence end, that passes them all.
        """
        if not self._fit(text, _words(text)[1], spoken):
            return None
        if self.valid(text, spoken):
            return text
        for cut in CLAUSE_END.finditer(text):
            clause = text[: cut.start()].rstrip(" ,;:—–-") + "."
            if self.valid(clause, spoken):
                return clause
        return None

    def _fit(self, text: str, words: list[str], spoken: list[str]) -> bool:
        content = _content(words)
        joined = " ".join(words)
        return (
            self._clear(text, words)
            and not NUMBERS.intersection(words)
            and not any(marker in joined for marker in CONCLUSIONS)
            and not VERDICTS.intersection(words)
            and not opens_with_verdict(words)
            and not TURN_WORDS.intersection(words)
            and not any(_overlap(content, _content(_words(old)[1])) for old in spoken)
        )

    def valid_request(self, text: str) -> bool:
        """Returns whether `text` may be spoken as a request for more time."""
        text, words = _words(text)
        return self._min_words <= len(words) <= self._max_words and self._clear(text, words)

    def _clear(self, text: str, words: list[str]) -> bool:
        return (
            FORBIDDEN_CHARS.search(text) is None
            and not MATH_WORDS.intersection(words)
            and MODELS.search(text) is None
            and INTERNALS.search(text) is None
            and not self._check.matches(text)
            and not THIRD_PERSON.intersection(words)
            and not self._owner.intersection(words)
            and PROCESS.search(text) is None
        )


def _words(text: str) -> tuple[str, list[str]]:
    text = text.strip().replace("’", "'")
    return text, words(text)


def _content(words: list[str]) -> set[str]:
    return {word for word in words if word not in STOP_WORDS}


def _overlap(new: set[str], old: set[str]) -> bool:
    return bool(new) and len(new & old) * 2 > len(new)
