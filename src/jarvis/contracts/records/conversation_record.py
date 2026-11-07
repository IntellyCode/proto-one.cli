from pydantic import BaseModel


class ConversationRecord(BaseModel):
    """One conversation, as stored in the `conversations` table."""

    conversation_id: str
    started_ts: float
    ended_ts: float | None
    n_turns: int
    ingested_ts: float | None
    captured_ts: float | None
