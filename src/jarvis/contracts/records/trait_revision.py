from typing import Literal

from pydantic import BaseModel

from jarvis.contracts.literals import Effort


class TraitRevision(BaseModel):
    """One change to a trait, as stored in the `trait_revisions` table.

    `before_hash` is the hash of the whole trait set before the change.
    """

    rev_id: str
    trait_id: str
    version: int
    op: Literal[
        "create",
        "adopt",
        "reword",
        "strengthen",
        "weaken",
        "merge",
        "split",
        "fade",
        "retire",
        "restore",
        "revert",
        "denis_edit",
        "decline",
    ]
    author: str
    model: str | None
    effort: Effort | None
    reason: str
    old_text: str | None
    new_text: str | None
    old_strength: float | None
    new_strength: float | None
    appraisal_ids: list[str] = []
    parent_ids: list[str] = []
    personality_version: str
    before_hash: str
    ts: float
    run_id: str | None
