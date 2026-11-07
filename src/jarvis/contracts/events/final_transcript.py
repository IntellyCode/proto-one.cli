from jarvis.contracts.events.event import Event
from jarvis.contracts.records.correction import Correction
from jarvis.contracts.records.token import Token
from jarvis.contracts.records.word import Word


class FinalTranscript(Event):
    """The complete transcript of a closed utterance.

    `text` is lexicon-corrected, `raw_text` is the Parakeet text, and `corrections` lists every
    span the lexicon replaced. `mean_confidence` is the mean token confidence.
    """

    utterance_id: str
    text: str
    raw_text: str
    words: list[Word]
    tokens: list[Token]
    corrections: list[Correction]
    t_start: float
    t_end: float
    mean_confidence: float | None
