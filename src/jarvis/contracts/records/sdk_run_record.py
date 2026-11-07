from pydantic import BaseModel

from jarvis.contracts.literals import Effort, Role


class SdkRunRecord(BaseModel):
    """One finished Claude SDK run, as stored in the `sdk_runs` table."""

    run_id: str
    role: Role
    model: str
    effort: Effort
    job_id: str
    started_ts: float
    finished_ts: float
    num_turns: int
    cost_usd: float | None
    stop_reason: str | None
    is_error: bool
