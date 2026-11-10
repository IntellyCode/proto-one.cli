from pydantic import BaseModel


class ReplayReport(BaseModel):
    """Smart Turn alone (baseline) and Smart Turn plus punctuation (policy) on the same pauses.

    A false commit is a hold or false-commit pause whose replayed commit silence comes before the
    owner resumed; the rate is over all samples. The end statistics are commit silences on ends;
    each is None without ends. `difference_ci` is the bootstrap 95 % interval, resampling
    sessions, of the policy's false-commit rate minus the baseline's. `baseline_commit_ms` and
    `policy_commit_ms` give each pause's replayed commit silence.
    """

    n_samples: int
    n_sessions: int
    baseline_false_commit_rate: float
    policy_false_commit_rate: float
    baseline_median_end_ms: float | None
    policy_median_end_ms: float | None
    baseline_p90_end_ms: float | None
    policy_p90_end_ms: float | None
    difference_ci: tuple[float, float]
    baseline_commit_ms: dict[str, float]
    policy_commit_ms: dict[str, float]
