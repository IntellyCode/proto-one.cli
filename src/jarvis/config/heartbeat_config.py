from pydantic import BaseModel, Field, PositiveFloat, PositiveInt


class HeartbeatConfig(BaseModel):
    """Heartbeat schedule, quiet hours, speaking threshold and per-tick limits.

    `quiet_start` and `quiet_end` are local `HH:MM` times. With the camera off, the owner counts
    as present while the latest user turn ended within `presence_window_min` minutes. `parallel`
    reads run at once in one tick, each in its own session. `steer_share` is the share of reads
    that goes to the owner's curiosity steers while their summed strength is at least 1. A steer's
    strength halves every `steer_half_life_days` days, and a steer closes after `steer_dry_reads`
    judged reads in a row off its idea. `find_files_top` is how many files and folders a file
    search returns first, to the tool and to steering, and `list_folder_top` how many entries a
    folder listing returns.
    `recent_days` is how far back the files the owner opened count as recent, and `max_turns` the
    most turns of one query of a read session, a runaway guard beside `max_budget_usd`.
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
    presence_window_min: int
    parallel: PositiveInt
    recent_days: PositiveInt
    max_turns: PositiveInt
    steer_share: float = Field(ge=0.0, le=1.0)
    steer_half_life_days: PositiveFloat
    steer_dry_reads: PositiveInt = Field(le=20)
    find_files_top: PositiveInt
    list_folder_top: PositiveInt
