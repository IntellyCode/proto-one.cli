from pydantic import BaseModel


class NameHit(BaseModel):
    """One phonetic match of the owner's name in a partial transcript.

    `token` is the matched text, `start_ts` and `end_ts` its span, `sentence_start_ts` the first
    word of the sentence carrying it, `keep_start_ts` the start of the kept audio after the
    pre-roll, and `confidence` the lowest token confidence of the match.
    """

    token: str
    start_ts: float
    end_ts: float
    sentence_start_ts: float
    keep_start_ts: float
    confidence: float
