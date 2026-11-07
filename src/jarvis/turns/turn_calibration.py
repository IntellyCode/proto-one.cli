from pathlib import Path
from typing import Self

from pydantic import BaseModel


class TurnCalibration(BaseModel):
    """End-of-turn weights and thresholds fitted from the pause log.

    `weights` holds `bias`, `p_audio` and one weight per `TurnFeatures` value; `thresholds` holds
    `t_min_ms`, `t_max_ms`, `t_hold_ms`, `t_short_utterance_ms`, `lo`, `hi` and
    `resume_window_ms`. `n_pauses` and
    `n_resumed` count the samples and their holds and false commits; `false_commit_rate` is the
    replayed rate at the chosen thresholds.
    """

    weights: dict[str, float]
    thresholds: dict[str, float]
    n_pauses: int
    n_resumed: int
    fitted_ts: float
    false_commit_rate: float

    @classmethod
    def load(cls, path: Path) -> Self | None:
        """Returns the calibration stored at `path`, or None when the file is absent."""
        return cls.model_validate_json(path.read_text()) if path.exists() else None
