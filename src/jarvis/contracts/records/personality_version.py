from typing import Any, Literal

from pydantic import BaseModel


class PersonalityVersion(BaseModel):
    """One weekly result of the character layer, as stored in `personality_versions`.

    `block_text` is the rendered "Who I am now" block and `rev_ids` the revisions this version
    adds.
    """

    version_id: str
    ts: float
    trait_hash: str
    block_text: str
    rev_ids: list[str]
    probe_scores: dict[str, Any] | None
    status: Literal["shadow", "active", "held", "reverted"]
    parent_version: str | None
