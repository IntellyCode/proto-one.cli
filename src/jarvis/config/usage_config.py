from typing import Self

from pydantic import BaseModel, PositiveFloat, model_validator


class UsageConfig(BaseModel):
    """The two refusal lines and the cadence of the availability probe.

    `pause_line_until` is spoken while a reset time is known and `pause_line_unknown` while it is
    unknown; both take `{owner}` and `{when}`. A pause probes Claude after
    `probe_min_interval_s`, doubles that wait after each failed probe up to `probe_max_interval_s`,
    and probes a known reset `probe_grace_s` after its time. `probe_timeout_s` caps one probe and
    `probe_budget_usd` caps the session it opens.
    """

    pause_line_until: str
    pause_line_unknown: str
    probe_min_interval_s: int
    probe_max_interval_s: int
    probe_grace_s: float
    probe_timeout_s: float
    probe_budget_usd: PositiveFloat

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        """Rejects a probe ceiling below its floor."""
        if self.probe_max_interval_s < self.probe_min_interval_s:
            raise ValueError("probe_max_interval_s is below probe_min_interval_s")
        return self
