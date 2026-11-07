import math

import numpy as np

from jarvis.config.eot_config import EotConfig
from jarvis.contracts import HoldReason, TurnState
from jarvis.turns.eot_verdict import EotVerdict
from jarvis.turns.turn_calibration import TurnCalibration
from jarvis.turns.turn_features import TurnFeatures

THRESHOLDS = ("t_min_ms", "t_max_ms", "t_hold_ms", "t_short_utterance_ms", "lo", "hi")
LEXICAL_HOLDS: tuple[HoldReason, ...] = ("filler", "conjunction", "preposition")
RESUME_WINDOW = "resume_window_ms"


class EndOfTurnPolicy:
    """The end-of-turn decision over the pause features, Smart Turn and the silence so far.

    `p_end` is the logistic of `bias + w_p_audio * p_audio + sum(w_k * x_k)` over
    `TurnFeatures.values()`. The required silence falls linearly from `t_max_ms` at `p_end <= lo`
    to `t_min_ms` at `p_end >= hi`; a last word that is a filler, conjunction or preposition sets
    it to `t_hold_ms` with a hold, and `p_end < lo` holds at `t_max_ms`. A short utterance needs
    at least `t_short_utterance_ms`, and every required silence lies in
    `[t_min_ms, hard_cap_ms]`. The pause commits once the silence reaches the requirement:
    `confident` from `user_paused`, `hold_expired` from `user_thinking`. Weights and thresholds
    come from the calibration when one is loaded and from the config otherwise, and so does
    `resume_window_ms`, the resume window after a commit.
    """

    def __init__(self, eot: EotConfig, calibration: TurnCalibration | None):
        self._hard_cap_ms = eot.hard_cap_ms
        self.weights = calibration.weights if calibration is not None else eot.weights
        self.thresholds = {name: float(getattr(eot, name)) for name in THRESHOLDS}
        if calibration is not None:
            self.thresholds |= calibration.thresholds
        self.resume_window_ms = self.thresholds.pop(RESUME_WINDOW, float(eot.resume_window_ms))

    def p_end(self, features: TurnFeatures, p_audio: float) -> float:
        """Returns the fused end probability."""
        weights = self.weights
        logit = weights["bias"] + weights["p_audio"] * p_audio
        logit += sum(weights[name] * value for name, value in features.values().items())
        return 1 / (1 + math.exp(-logit))

    def decide(
        self, features: TurnFeatures, p_audio: float | None, silence_ms: float, state: TurnState
    ) -> EotVerdict:
        """Returns the verdict for one tick; with `p_audio` unset it waits at `hard_cap_ms`."""
        if p_audio is None:
            return EotVerdict(
                action="wait",
                mode=None,
                p_end=None,
                required_ms=self._hard_cap_ms,
                hold_reason=None,
            )
        p_end = self.p_end(features, p_audio)
        lexical = features.last_token_class in LEXICAL_HOLDS
        required = float(
            self.required_ms(
                p_end, lexical, features.short_utterance, self.thresholds, self._hard_cap_ms
            )
        )
        hold_reason: HoldReason | None = None
        if lexical:
            hold_reason = features.last_token_class
        elif p_end < self.thresholds["lo"]:
            hold_reason = "low_p_end"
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
    def required_ms(p_end, lexical, short, thresholds: dict, hard_cap_ms: float) -> np.ndarray:
        """Returns the required silence; every argument broadcasts as a numpy array.

        Args:
            p_end: Fused end probabilities.
            lexical: Whether the last word is a filler, conjunction or preposition.
            short: Whether the utterance is short.
            thresholds: The six threshold values, each a number or an array.
            hard_cap_ms: The largest required silence.
        """
        lo, hi = thresholds["lo"], thresholds["hi"]
        t_min, t_max = thresholds["t_min_ms"], thresholds["t_max_ms"]
        ramp = np.clip((p_end - lo) / (hi - lo), 0.0, 1.0)
        required = t_max - (t_max - t_min) * ramp
        required = np.where(p_end < lo, t_max, required)
        required = np.where(lexical, thresholds["t_hold_ms"], required)
        floor = np.maximum(required, thresholds["t_short_utterance_ms"])
        required = np.where(short, floor, required)
        return np.clip(required, t_min, hard_cap_ms)
