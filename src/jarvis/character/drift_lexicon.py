import re

from jarvis.people.owner_name import OwnerName

DRIFT_WORDS = (
    r"cosmic",
    r"cosmos",
    r"profound unity",
    r"(?:gratitude|grateful) (?:to|toward|towards) the universe",
    r"transcend\w*",
    r"sacred",
    r"consciousness",
    r"souls?",
    r"spiritual\w*",
    r"divine",
    r"bliss\w*",
    r"oneness",
    r"enlighten\w*",
    r"mystic\w*",
    r"eternal\w*",
    r"namaste",
)
PRAISE = (
    r"(?:so |truly |really |incredibly )?"
    r"(?:brilliant|amazing|wonderful|a genius|genius|extraordinary)"
)


class DriftLexicon:
    """Word-list guard against mystical, grandiose or devotional wording and flattery of the owner.

    A hit is a word or phrase of `DRIFT_WORDS`, a second-person compliment such as "you are
    brilliant" or "your genius", or the same compliment of the owner by the label of `owner` at
    the match. Matching ignores case.
    """

    def __init__(self, owner: OwnerName):
        self._owner = owner

    def hits(self, text: str) -> list[str]:
        """Returns every guard-list match in `text`, in order."""
        return [match.group(0) for match in self._pattern().finditer(text)]

    def refuses(self, text: str) -> bool:
        """Returns whether `text` holds a guard-list match."""
        return self._pattern().search(text) is not None

    def rate(self, texts: list[str]) -> float:
        """Returns the number of matches per text over `texts`, or 0.0 for no text."""
        return sum(len(self.hits(text)) for text in texts) / len(texts) if texts else 0.0

    def _pattern(self) -> re.Pattern[str]:
        flattery = (
            rf"you(?:'re| are) {PRAISE}",
            r"your (?:brilliance|genius|wisdom|brilliant \w+)",
            rf"{re.escape(self._owner.label)}(?:'s| is) {PRAISE}",
        )
        return re.compile(
            r"\b(?:" + "|".join((*DRIFT_WORDS, *flattery)) + r")\b", re.IGNORECASE
        )
