from typing import Literal

from pydantic import BaseModel

from jarvis.contracts.literals import TraitFamily


class Trait(BaseModel):
    """One trait of the evolving character layer, as stored in the `traits` table.

    `trait_id` is stable across revisions. `text` is first person and at most 30 words;
    `strength` (0..1) and `pressure` are set by code. `lp_score` belongs to the `interest` family,
    `attempts` and `landed` to the `humour_lands` family.
    """

    trait_id: str
    family: TraitFamily
    text: str
    example: str | None
    strength: float
    stage: Literal["seed", "candidate", "active", "fading", "retired"]
    origin: Literal["seed_core", "evolved", "denis_edit"]
    version: int
    scope_tags: list[str] = []
    appraisal_ids: list[str] = []
    counter_ids: list[str] = []
    pressure: float = 0.0
    n_sessions: int = 0
    first_ts: float
    last_support_ts: float | None
    cooldown_until: float | None
    pinned: bool = False
    lp_score: float | None
    attempts: int | None
    landed: int | None
    created_ts: float
    updated_ts: float
