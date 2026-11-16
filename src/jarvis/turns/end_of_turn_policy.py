import copy
import math

import numpy as np

from jarvis.config.eot_config import EotConfig
from jarvis.contracts import HoldReason, TurnState
from jarvis.turns.eot_verdict import EotVerdict
from jarvis.turns.turn_calibration import TurnCalibration
from jarvis.turns.turn_features import FEATURES, TurnFeatures

THRESHOLDS = ("t_min_ms", "t_max_ms", "t_short_utterance_ms", "lo", "hi")
WEIGHTS = ("bias", *FEATURES)
RESUME_WINDOW = "resume_window_ms"


class EndOfTurnPolicy:
    """The end-of-turn decision over the pause features, Smart Turn and the silence so far.

    `p_end` is the logistic of `bias + w_p_audio * p_audio + sum(w_k * x_k)` over
    `TurnFeatures.values()`. The required silence falls linearly from `t_max_ms` at `p_end <= lo`
    to `t_min_ms` at `p_end >= hi`, and `p_end < lo` holds at `t_max_ms`. A short utterance needs
    at least `t_short_utterance_ms`, and every required silence lies in
    `[t_min_ms, hard_cap_ms]`. The pause commits once the silence reaches the requirement:
    `confident` from `user_paused`, `hold_expired` from `user_thinking`. Weights and thresholds
    come from the config, and a calibration that matches `eot.rule_version` and `FEATURES`
    replaces the values it holds; its other names are dropped. So does `resume_window_ms`, the
    resume window after a commit. Each decision reads the thresholds of its speaker from the
    calibration's `persons`, and the shared thresholds for a speaker the calibration lacks.
    """

    def __init__(self, eot: EotConfig, calibration: TurnCalibration | None):
        self._hard_cap_ms = eot.hard_cap_ms
        self.weights = {name: eot.weights.get(name, 0.0) for name in WEIGHTS}
        self.thresholds = {name: float(getattr(eot, name)) for name in THRESHOLDS}
        self.resume_window_ms = float(eot.resume_window_ms)
        self.persons: dict[str, dict[str, float]] = {}
        if calibration is not None and calibration.matches(eot.rule_version):
            self.weights |= {n: w for n, w in calibration.weights.items() if n in self.weights}
            self.thresholds |= {n: v for n, v in calibration.thresholds.items() if n in THRESHOLDS}
            self.resume_window_ms = calibration.thresholds.get(RESUME_WINDOW, self.resume_window_ms)
            self.persons = {
                person: self.thresholds | {n: v for n, v in values.items() if n in THRESHOLDS}
                for person, values in calibration.persons.items()
            }

    def with_features(self, names: tuple[str, ...]) -> "EndOfTurnPolicy":
        """Returns a copy that weighs `bias` and the features in `names`, every other weight 0."""
        policy = copy.copy(self)
        policy.weights = {
            name: weight if name == "bias" or name in names else 0.0
            for name, weight in self.weights.items()
        }
        return policy

    def p_end(self, features: TurnFeatures, p_audio: float) -> float:
        """Returns the fused end probability."""
        weights = self.weights
        logit = weights["bias"] + weights["p_audio"] * p_audio
        logit += sum(weights[name] * value for name, value in features.values().items())
        return 1 / (1 + math.exp(-logit))

    def thresholds_for(self, person_id: str | None) -> dict[str, float]:
        """Returns the thresholds of `person_id`, the shared ones for a person without a fit."""
        return self.persons.get(person_id, self.thresholds)

    def decide(
        self,
        features: TurnFeatures,
        p_audio: float | None,
        silence_ms: float,
        state: TurnState,
        person_id: str | None,
    ) -> EotVerdict:
        """Returns the verdict for one tick of `person_id`'s pause.

        With `p_audio` unset it waits at `hard_cap_ms`.
        """
        if p_audio is None:
            return EotVerdict(
                action="wait",
                mode=None,
                p_end=None,
                required_ms=self._hard_cap_ms,
                hold_reason=None,
            )
        p_end = self.p_end(features, p_audio)
        thresholds = self.thresholds_for(person_id)
        required = float(
            self.required_ms(p_end, features.short_utterance, thresholds, self._hard_cap_ms)
        )
        hold_reason: HoldReason | None = "low_p_end" if p_end < thresholds["lo"] else None
        if silence_ms >= required:
            mode = "hold_expired" if state == "user_thinking" else "confident"
            return EotVerdict(
                action="commit",
                mode=mode,
                p_end=p_end,
                required_ms=required,
                hold_reason=hold_reason,
            )
        return EotVerdict(
            action="hold" if hold_reason is not None else "wait",
            mode=None,
            p_end=p_end,
            required_ms=required,
            hold_reason=hold_reason,
        )

    @staticmethod
    def required_ms(p_end, short, thresholds: dict, hard_cap_ms: float) -> np.ndarray:
        """Returns the required silence; every argument broadcasts as a numpy array.

        Args:
            p_end: Fused end probabilities.
            short: Whether the utterance is short.
            thresholds: The five threshold values, each a number or an array.
            hard_cap_ms: The largest required silence.
        """
        lo, hi = thresholds["lo"], thresholds["hi"]
        t_min, t_max = thresholds["t_min_ms"], thresholds["t_max_ms"]
        ramp = np.clip((p_end - lo) / (hi - lo), 0.0, 1.0)
        required = t_max - (t_max - t_min) * ramp
        required = np.where(p_end < lo, t_max, required)
        floor = np.maximum(required, thresholds["t_short_utterance_ms"])
        required = np.where(short, floor, required)
        return np.clip(required, t_min, hard_cap_ms)
