from pydantic import BaseModel

from jarvis.contracts.literals import EotMode, TokenClass


class EotConfig(BaseModel):
    """End-of-turn policy: start weights, required-silence thresholds, calibration and hold words.

    `weights` holds `bias` and one weight per end-of-turn feature. `bounds` holds the calibration
    range `[low, high]` of each threshold it names. `resume_window_ms` is the starting resume
    window after a commit, and the calibration keeps it within `resume_bounds_ms`. `hold_words`
    lists the words of each lexical hold class.
    """

    mode: EotMode
    t_min_ms: int
    t_max_ms: int
    t_hold_ms: int
    t_short_utterance_ms: int
    lo: float
    hi: float
    resume_window_ms: int
    resume_bounds_ms: tuple[int, int]
    risk_budget: float
    hard_cap_ms: int
    patient_commit_ms: int
    weights: dict[str, float]
    bounds: dict[str, tuple[int, int]]
    max_step_ms: int
    min_pauses: int
    min_resumed: int
    hold_words: dict[TokenClass, list[str]]
    store_audio: bool
    pause_audio_cap: int
    rule_version: str
