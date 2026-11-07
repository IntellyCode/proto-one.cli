from jarvis.contracts.events.event import Event
from jarvis.contracts.records.token import Token
from jarvis.contracts.records.word import Word


class PartialTranscript(Event):
    """The running raw transcript of the current utterance, with its words and raw tokens."""

    utterance_id: str
    text: str
    words: list[Word]
    tokens: list[Token] = []
