from pathlib import Path
from typing import Self

from pydantic import BaseModel, ValidationError

from jarvis.turns.turn_features import FEATURES


class TurnCalibration(BaseModel):
    """End-of-turn weights and thresholds fitted from the pause log.

    `rule_version` and `features` name the policy the fit belongs to; `features` lists
    `FEATURES`. `weights` holds `bias` and one weight per feature; `thresholds` holds
    `t_min_ms`, `t_max_ms`, `t_short_utterance_ms`, `lo`, `hi` and `resume_window_ms`, the shared
    values. `persons` holds each speaker's `t_min_ms`, `t_max_ms`, `t_short_utterance_ms`, `lo`
    and `hi`, by person id.
    `n_pauses` and `n_resumed` count the samples and their holds and false commits;
    `false_commit_rate` is the replayed rate at the chosen thresholds.
    """

    rule_version: str
    features: list[str]
    weights: dict[str, float]
    thresholds: dict[str, float]
    persons: dict[str, dict[str, float]]
    n_pauses: int
    n_resumed: int
    fitted_ts: float
    false_commit_rate: float

    @classmethod
    def load(cls, path: Path) -> Self | None:
        """Returns the calibration stored at `path`; an absent or unreadable file gives None."""
        if not path.exists():
            return None
        try:
            return cls.model_validate_json(path.read_text())
        except ValidationError:
            return None

    def matches(self, rule_version: str) -> bool:
        """Returns whether the fit belongs to `rule_version` and the running `FEATURES`."""
        return self.rule_version == rule_version and self.features == list(FEATURES)
