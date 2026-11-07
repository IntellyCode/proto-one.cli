from pydantic import BaseModel, PositiveFloat


class HeartbeatConfig(BaseModel):
    """Heartbeat schedule, quiet hours, speaking threshold and per-tick limits.

    `quiet_start` and `quiet_end` are local `HH:MM` times. With the camera off, the owner counts
    as present while the latest user turn ended within `presence_window_min` minutes.
    """

    enabled: bool
    quiet_start: str
    quiet_end: str
    present_interval_min: int
    absent_interval_min: int
    after_conversation_min: int
    proactive_cooldown_min: int
    importance_to_speak: int
    tool_cap: int
    max_budget_usd: PositiveFloat
    reread_after_h: int
    presence_window_min: int
