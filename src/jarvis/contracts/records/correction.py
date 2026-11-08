from typing import Literal

from pydantic import BaseModel


class Correction(BaseModel):
    """One lexicon correction of a raw transcript span to a canonical term.

    `start` and `end` are the term's offsets in the corrected text. `alias_id` names the alias
    that matched when `method` is `alias`.
    """

    raw_span: str
    term: str
    term_id: str
    alias_id: str | None
    method: Literal["alias", "fuzzy"]
    cost: float
    start_ts: float
    end_ts: float
    start: int = 0
    end: int = 0
