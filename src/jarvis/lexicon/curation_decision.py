from typing import Literal

from pydantic import BaseModel


class CurationDecision(BaseModel):
    """The curator model's judgement of one evidence span.

    `meant` is the canonical spelling the owner meant, or None when the span was heard right.
    `signal` names the evidence: Claude's answer resolved the span, the owner repeated or
    corrected it, it is a wiki name, or the owner undid a correction applied to it.
    """

    turn_id: str
    raw_span: str
    meant: str | None
    signal: Literal["claude_resolved", "owner_repeated", "owner_corrected", "wiki_name", "undo"]
    confidence: float
    reason: str
