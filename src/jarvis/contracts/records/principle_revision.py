from typing import Any, Literal

from pydantic import BaseModel

from jarvis.contracts.literals import Effort


class PrincipleRevision(BaseModel):
    """One versioned change to a principle, as stored in the `principle_revisions` table."""

    rev_id: str
    principle_id: str
    version: int
    op: Literal[
        "create",
        "promote",
        "reword",
        "rescope",
        "add_example",
        "merge",
        "split",
        "demote",
        "retire",
        "restore",
        "revert",
    ]
    author: str
    model: str | None
    effort: Effort | None
    reason: str
    old_text: str | None
    new_text: str | None
    old_attrs: dict[str, Any] | None
    new_attrs: dict[str, Any] | None
    parent_ids: list[str]
    observation_ids: list[str]
    ts: float
    run_id: str | None
