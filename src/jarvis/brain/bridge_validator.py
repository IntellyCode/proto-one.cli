import re

from jarvis.brain.aside_validator import (
    CONCLUSIONS,
    PROCESS,
    THIRD_PERSON,
    opens_with_verdict,
)

OPENERS = frozenset({"yes", "no", "yeah", "yep", "nope"})
FILLERS = frozenset({"um", "umm", "uh", "uhh", "erm"})
BANNED_PHRASES = ("i don't know", "i do not know", "let me check")
ANSWERS = re.compile(
    r"\b(?:of course|obviously|it is|it's|that is|that's|they are|they're)\b", re.IGNORECASE
)


class BridgeValidator:
    """Checks the fast voice's lines.

    A floor-taking line is at most two short sentences of at most `max_words` words in all. It is
    rejected when it holds a digit or a question mark, opens with yes or no, opens its content
    with a verdict ("mostly", "partly", "because", ...), reads as an answer ("of course",
    "it's", "that's", a conclusion marker), says "I don't know", promises ("will",
    "I'll", "let me check") or reports on its own process ("let me think", "a moment"). A social
    reply is at most `social_max_words` words. Neither holds a filler word ("um", "uh") or speaks
    of the owner in the third person.
    """

    def __init__(self, max_words: int, social_max_words: int):
        self._max_words = max_words
        self._social_max_words = social_max_words

    def valid(self, text: str) -> bool:
        """Returns whether `text` is a valid floor-taking line."""
        words = _words(text)
        joined = " ".join(words)
        return (
            self._spoken(text, words, self._max_words)
            and "?" not in text
            and words[0] not in OPENERS
            and not opens_with_verdict(words)
            and ANSWERS.search(text.replace("’", "'")) is None
            and not any(marker in joined for marker in CONCLUSIONS)
            and not any(word == "will" or word.endswith("'ll") for word in words)
            and not any(phrase in joined for phrase in BANNED_PHRASES)
            and PROCESS.search(text) is None
        )

    def valid_reply(self, text: str) -> bool:
        """Returns whether `text` is a valid social reply."""
        return self._spoken(text, _words(text), self._social_max_words)

    def _spoken(self, text: str, words: list[str], max_words: int) -> bool:
        return (
            bool(words)
            and len(re.findall(r"[.!?]+", text.strip().rstrip(".!?"))) <= 1
            and len(words) <= max_words
            and re.search(r"\d", text) is None
            and not any(word in FILLERS for word in words)
            and not THIRD_PERSON.intersection(words)
        )


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z']+", text.strip().replace("’", "'").lower())
