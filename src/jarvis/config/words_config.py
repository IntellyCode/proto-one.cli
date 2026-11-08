from pydantic import BaseModel

from jarvis.contracts.literals import TokenClass


class WordsConfig(BaseModel):
    """The word lists shared by the components that classify or filter words.

    `filler` holds the hesitation sounds, `conjunction` and `preposition` the words that hold a
    turn open, and `acknowledgment` the words that make a backchannel. The end-of-turn features
    read `hold_words`; the bridge validator and the lexicon read `filler`; the backchannel guard
    reads `acknowledgment`; pause replay reads `filler` and `conjunction` together.
    """

    filler: list[str]
    conjunction: list[str]
    preposition: list[str]
    acknowledgment: list[str]

    @property
    def hold_words(self) -> dict[TokenClass, list[str]]:
        """The end-of-turn hold classes and their words."""
        return {
            "filler": self.filler,
            "conjunction": self.conjunction,
            "preposition": self.preposition,
        }
