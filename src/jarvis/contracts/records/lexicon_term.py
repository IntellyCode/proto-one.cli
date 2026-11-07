from typing import Literal

from pydantic import BaseModel

from jarvis.contracts.literals import LexiconState


class LexiconTerm(BaseModel):
    """One canonical spelling the lexicon corrects towards, as stored in `lexicon_terms`."""

    term_id: str
    person_id: str = "owner"
    term: str
    kind: Literal["name", "term", "phrase"]
    source: Literal["seed", "wiki", "owner_typed", "correction", "cited"]
    state: LexiconState
    hits: int
    created_ts: float
    last_seen_ts: float | None
