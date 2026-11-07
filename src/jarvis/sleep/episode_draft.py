from pydantic import BaseModel


class EpisodeDraft(BaseModel):
    """The summary of a conversation proposed by the ingest query, importance on a 1 to 10 scale."""

    text: str
    topics: list[str]
    importance: int
