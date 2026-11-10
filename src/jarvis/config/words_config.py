from pydantic import BaseModel


class WordsConfig(BaseModel):
    """The word lists shared by the components that filter words.

    `filler` holds the hesitation sounds and `acknowledgment` the words that make a backchannel.
    The lexicon reads `filler`; the backchannel guard reads `acknowledgment`.
    """

    filler: list[str]
    acknowledgment: list[str]
