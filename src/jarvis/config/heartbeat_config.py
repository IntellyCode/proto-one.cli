from pydantic import BaseModel, Field, PositiveFloat, PositiveInt


class HeartbeatConfig(BaseModel):
    """Heartbeat schedule, quiet hours, speaking threshold and per-tick limits.

    `quiet_start` and `quiet_end` are local `HH:MM` times. With the camera off, the owner counts
    as present while the latest user turn ended within `presence_window_min` minutes. `parallel`
    reads run at once in one tick, each in its own session. `walk_depth` is how many folder levels
    below the root the walk that finds wikis and documents goes. A document changed within
    `document_days` days counts as recent, and `document_share` is the share of undirected reads
    offered to documents first.
    """

    enabled: bool
    quiet_start: str
    quiet_end: str
    present_interval_min: int
    absent_interval_min: int
    after_conversation_min: int
    proactive_cooldown_min: int
    importance_to_speak: int
    max_budget_usd: PositiveFloat
    reread_after_h: int
    presence_window_min: int
    parallel: PositiveInt
    walk_depth: PositiveInt
    document_days: PositiveInt
    document_share: float = Field(ge=0.0, le=1.0)
