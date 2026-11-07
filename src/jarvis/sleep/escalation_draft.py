from pydantic import BaseModel


class EscalationDraft(BaseModel):
    """One item the ingest query flags for deep reasoning by Opus, with the reason it needs it."""

    question: str
    reason: str
