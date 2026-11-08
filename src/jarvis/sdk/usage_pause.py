from pydantic import BaseModel


class UsagePause(BaseModel):
    """One recorded pause of Claude usage.

    `paused_since` is when the limit was observed. `resets_at` is the Unix time of the reset when
    the SDK reported it. `last_probe_ts` and `interval_s` place the next availability probe, and
    `attempts` counts the failed probes since the pause began. `detail` is the limit prose the
    SDK delivered.
    """

    paused_since: float
    resets_at: float | None
    last_probe_ts: float | None
    interval_s: float
    attempts: int
    detail: str | None
