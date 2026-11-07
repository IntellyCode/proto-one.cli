from pydantic import BaseModel


class EscalationResult(BaseModel):
    """The Opus answer to one escalation and its estimated cost."""

    escalation_id: str
    answer: str
    cost_usd: float | None
