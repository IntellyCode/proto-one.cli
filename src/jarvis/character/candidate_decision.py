from typing import Literal

from pydantic import BaseModel


class CandidateDecision(BaseModel):
    """Claude's decision on one due candidate of the character layer.

    `recognise` says whether Claude, reading the record, recognises the pattern as something it
    likes or dislikes. `text` is the trait in Claude's own words and `example` at most one concrete
    example. `reason` quotes the record. `target_id` names the trait a `merge` joins, and
    `split_text` is the second trait of a `split`. `predictions` maps each held-out pair id to the
    item the trait prefers.
    """

    trait_id: str
    recognise: Literal["like", "dislike", "neither"]
    op: Literal["adopt", "reword", "strengthen", "weaken", "merge", "split", "decline"]
    text: str | None = None
    example: str | None = None
    reason: str
    target_id: str | None = None
    split_text: str | None = None
    scope_tags: list[str] = []
    predictions: dict[str, Literal["A", "B"]] = {}
