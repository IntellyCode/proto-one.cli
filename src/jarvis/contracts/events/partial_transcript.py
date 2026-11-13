from typing import ClassVar

from jarvis.contracts.events.event import Event
from jarvis.contracts.records.correction import Correction
from jarvis.contracts.records.token import Token
from jarvis.contracts.records.word import Word


class PartialTranscript(Event):
    """The running transcript of the current utterance, with its words and raw tokens.

    `text` is lexicon-corrected and `raw_text` is the Parakeet text; `corrections` lists every
    span the lexicon replaced. `audio_end_ts` is the time of the last audio sample the transcript
    covers.
    """

    lossy: ClassVar[bool] = True

    utterance_id: str
    text: str
    words: list[Word]
    tokens: list[Token] = []
    raw_text: str = ""
    corrections: list[Correction] = []
    audio_end_ts: float = 0.0
