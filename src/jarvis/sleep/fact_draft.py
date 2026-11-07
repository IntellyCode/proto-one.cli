from pydantic import BaseModel


class FactDraft(BaseModel):
    """One fact proposed by the ingest query, importance on a 1 to 10 scale."""

    text: str
    subject: str
    importance: int
    source_turn_ids: list[str]
