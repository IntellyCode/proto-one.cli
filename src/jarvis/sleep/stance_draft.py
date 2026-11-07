from pydantic import BaseModel


class StanceDraft(BaseModel):
    """One position of Jarvis on a topic proposed by the ingest query, with its evidence refs."""

    topic: str
    text: str
    confidence: float
    evidence_refs: list[str]
    source_turn_ids: list[str]
