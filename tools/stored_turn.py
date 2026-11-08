from pydantic import BaseModel


class StoredTurn(BaseModel):
    """One row of the `turns` table, with the fields the harness reads."""

    turn_id: str
    conversation_id: str
    speaker: str
    channel: str
    t_start: float
    t_end: float
    text: str
    latency_to_first_audio_ms: float | None
    bridge_source: str | None
    bridge_text: str | None
    created_ts: float
