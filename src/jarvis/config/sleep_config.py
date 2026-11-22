from pydantic import BaseModel, PositiveFloat, PositiveInt


class SleepConfig(BaseModel):
    """Maintenance tier schedule, per-session caps in USD, and audit settings.

    `daily_at` is a local `HH:MM` time. The caps bound one Claude session each:
    `ingest_budget_usd` the sleep ingest, `daily_budget_usd` the daily summary,
    `gist_budget_usd` each gist write, rewrite and revision, and `check_budget_usd` each sentence
    check.

    At shutdown the daily and weekly tiers run when their next slot falls within
    `shutdown_ahead_h` hours, bounded by `shutdown_cap_s` seconds for both together.

    `ingest_max_attempts` and `ingest_backoff_s` govern the retries of every end pass over a
    conversation, ingest and capture: a failed pass waits `ingest_backoff_s` seconds, doubling
    with each failure, and the `ingest_max_attempts`-th failure parks it until the next start.
    """

    light_every_min: int
    light_after_worker_s: int
    long_every_min: int
    long_stale_h: int
    daily_at: str
    shutdown_ahead_h: PositiveFloat
    shutdown_cap_s: PositiveFloat
    ingest_budget_usd: PositiveFloat
    daily_budget_usd: PositiveFloat
    gist_budget_usd: PositiveFloat
    check_budget_usd: PositiveFloat
    ingest_max_attempts: PositiveInt
    ingest_backoff_s: PositiveFloat
    audit_gists: int
    reflection_threshold: int
