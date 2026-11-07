from typing import Any, Literal

from pydantic import BaseModel


class LexiconRevision(BaseModel):
    """One change to a lexicon term or alias, as stored in `lexicon_revisions`."""

    rev_id: str
    person_id: str
    target_id: str
    op: Literal[
        "add_term",
        "promote",
        "propose_alias",
        "support_alias",
        "accept_alias",
        "block_alias",
        "retire_alias",
        "undo",
    ]
    author: Literal["curator", "owner", "seed", "harvest"]
    model: str | None
    reason: str
    evidence: list[dict[str, Any]]
    confidence: float | None
    run_id: str | None
    ts: float
