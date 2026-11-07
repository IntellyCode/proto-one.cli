import string

from jarvis.contracts import Token, TokenClass

TRAILING = string.punctuation + string.whitespace


class TokenClassifier:
    """Classifies the last word of a raw Parakeet token stream.

    The word is read with its punctuation stripped and looked up in the hold-word lists; the
    trailing punctuation gives `question` for a `?` and `period` for a `.` or `!`. A question
    mark outranks a hold word, and a hold word outranks a period.
    """

    def __init__(self, hold_words: dict[TokenClass, list[str]]):
        self._classes = {
            word.lower(): token_class for token_class, words in hold_words.items() for word in words
        }

    def classify(self, tokens: list[Token]) -> TokenClass:
        """Returns the class of the last word of `tokens`."""
        text = "".join(token.text for token in tokens)
        tail = text[len(text.rstrip(TRAILING)) :]
        if "?" in tail:
            return "question"
        word = self.last_word(tokens)
        if word in self._classes:
            return self._classes[word]
        if "." in tail or "!" in tail:
            return "period"
        return "other"

    @staticmethod
    def last_word(tokens: list[Token]) -> str | None:
        """Returns the last word of `tokens`, lower-cased with its punctuation stripped."""
        words = "".join(token.text for token in tokens).rstrip(TRAILING).split()
        return words[-1].strip(string.punctuation).lower() if words else None
