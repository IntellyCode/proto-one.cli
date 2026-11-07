from pydantic import BaseModel, PositiveFloat


class SleepConfig(BaseModel):
    """Maintenance tier schedule, per-session caps in USD, dedup and audit settings.

    `daily_at` is a local `HH:MM` time. The caps bound one Claude session each:
    `ingest_budget_usd` the sleep ingest, `dedup_budget_usd` the fact dedup,
    `daily_budget_usd` the daily summary, `gist_budget_usd` each gist write, rewrite and revision,
    and `check_budget_usd` each sentence check.
    """

    light_every_min: int
    light_after_worker_s: int
    long_every_min: int
    long_stale_h: int
    daily_at: str
    ingest_budget_usd: PositiveFloat
    dedup_budget_usd: PositiveFloat
    daily_budget_usd: PositiveFloat
    gist_budget_usd: PositiveFloat
    check_budget_usd: PositiveFloat
    dedup_min_cosine: float
    audit_gists: int
    reflection_threshold: int
