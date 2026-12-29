from typing import Literal

from pydantic import BaseModel


class Correction(BaseModel):
    """One lexicon correction of a raw transcript span to a canonical term.

    `start` and `end` are the term's offsets in the corrected text. `method` is `alias` when an
    alias mapped the span and `fuzzy` when its sound and spelling did.
    """

    raw_span: str
    term: str
    method: Literal["alias", "fuzzy"]
    cost: float
    start_ts: float
    end_ts: float
    start: int = 0
    end: int = 0
