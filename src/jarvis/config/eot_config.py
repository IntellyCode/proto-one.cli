from pydantic import BaseModel

from jarvis.contracts.literals import EotMode


class EotConfig(BaseModel):
    """End-of-turn policy: start weights, required-silence thresholds and calibration.

    `weights` holds `bias` and one weight per end-of-turn feature. `bounds` holds the calibration
    range `[low, high]` of each threshold it names. `resume_window_ms` is the starting resume
    window after a commit, and the calibration keeps it within `resume_bounds_ms`. `lo` and `hi`
    are the starting probability thresholds; the calibration fits them within `lo_bounds` and
    `hi_bounds`. The calibration holds the replayed false-commit rate inside `false_commit_band`
    `[low, high]`. It reads the pauses of `fit_rule_versions` that start within `fit_window_days`
    of the latest one, and pools each person's thresholds toward the shared ones with a prior of
    `person_prior_pauses` pauses.
    """

    mode: EotMode
    t_min_ms: int
    t_max_ms: int
    t_short_utterance_ms: int
    lo: float
    hi: float
    lo_bounds: tuple[float, float]
    hi_bounds: tuple[float, float]
    resume_window_ms: int
    resume_bounds_ms: tuple[int, int]
    false_commit_band: tuple[float, float]
    hard_cap_ms: int
    patient_commit_ms: int
    weights: dict[str, float]
    bounds: dict[str, tuple[int, int]]
    max_step_ms: int
    min_pauses: int
    min_resumed: int
    store_audio: bool
    pause_audio_cap: int
    rule_version: str
    fit_rule_versions: list[str]
    fit_window_days: float
    person_prior_pauses: float
