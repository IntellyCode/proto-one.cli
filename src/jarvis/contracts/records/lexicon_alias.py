from typing import Any

from pydantic import BaseModel

from jarvis.contracts.literals import AliasState


class LexiconAlias(BaseModel):
    """One mishearing mapped to a lexicon term, as stored in `lexicon_aliases`.

    Each `evidence` item is `{turn_id, conversation_id, raw_span, signal, confidence}`.
    """

    alias_id: str
    term_id: str
    person_id: str = "owner"
    alias: str
    state: AliasState
    confidence: float
    evidence: list[dict[str, Any]]
    n_conversations: int
    hits: int
    undone: int
    created_ts: float
    accepted_ts: float | None
    retired_ts: float | None
    retired_reason: str | None
