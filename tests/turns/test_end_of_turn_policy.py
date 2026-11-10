from pathlib import Path

import numpy as np
import pytest

from jarvis.config import JarvisConfig
from jarvis.turns.end_of_turn_policy import EndOfTurnPolicy
from jarvis.turns.turn_calibration import TurnCalibration
from jarvis.turns.turn_features import FEATURES
from tests.turns.fakes import features
from tests.turns.samples import WORKED_EOT

DEFAULTS = JarvisConfig.load(Path(__file__).parents[2] / "config" / "jarvis.yaml")
EOT = DEFAULTS.turns.eot.model_copy(update=WORKED_EOT)


def policy(**overrides: object) -> EndOfTurnPolicy:
    return EndOfTurnPolicy(EOT.model_copy(update=overrides), None)


def calibration(**overrides: object) -> TurnCalibration:
    fields = {
        "rule_version": EOT.rule_version,
        "features": list(FEATURES),
        "weights": dict.fromkeys(["bias", *FEATURES], 0.0) | {"bias": 10.0},
        "thresholds": {"t_min_ms": 450.0},
        "n_pauses": 200,
        "n_resumed": 40,
        "fitted_ts": 0.0,
        "false_commit_rate": 0.04,
    }
    return TurnCalibration.model_validate(fields | overrides)


@pytest.mark.parametrize(
    ("p_audio", "overrides", "required"),
    [
        (0.95, {"closing_mark": "question"}, 600),
        (0.96, {"closing_mark": "period", "n_words": 2, "short_utterance": True}, 900),
        (0.93, {"closing_mark": "period"}, 681),
        (0.69, {"closing_mark": "period"}, 1851),
    ],
)
def test_worked_start_value_examples(p_audio: float, overrides: dict, required: float):
    verdict = policy().decide(features(**overrides), p_audio, 300, "user_paused")
    assert verdict.required_ms == pytest.approx(required, abs=6)


def test_unset_smart_turn_score_waits():
    verdict = policy().decide(features(), None, 5000, "user_paused")
    assert (verdict.action, verdict.p_end, verdict.hold_reason) == ("wait", None, None)
    assert verdict.required_ms == EOT.hard_cap_ms


def test_p_end_is_the_logistic_of_the_weighted_sum():
    p_end = policy().p_end(features(closing_mark="question"), 0.95)
    assert p_end == pytest.approx(1 / (1 + np.exp(-(-6.0 + 8.0 * 0.95 + 1.0))))


def test_a_feature_without_a_configured_weight_weighs_nothing():
    plain = policy().p_end(features(), 0.95)
    assert policy().p_end(features(closing_mark="comma"), 0.95) == plain


def test_low_p_end_holds_at_t_max():
    verdict = policy().decide(features(), 0.2, 300, "user_paused")
    assert (verdict.action, verdict.hold_reason) == ("hold", "low_p_end")
    assert verdict.p_end < EOT.lo
    assert verdict.required_ms == EOT.t_max_ms


def test_high_p_end_waits_without_a_hold_until_the_requirement():
    verdict = policy().decide(features(closing_mark="question"), 0.99, 500, "user_paused")
    assert (verdict.action, verdict.mode, verdict.hold_reason) == ("wait", None, None)
    assert verdict.required_ms == EOT.t_min_ms


def test_short_utterance_raises_the_requirement():
    short = features(closing_mark="question", n_words=2, short_utterance=True)
    verdict = policy().decide(short, 0.99, 700, "user_paused")
    assert verdict.required_ms == EOT.t_short_utterance_ms
    assert verdict.action == "wait"


def test_requirement_lies_between_t_min_and_the_hard_cap():
    capped = policy(hard_cap_ms=1000, t_max_ms=2500).decide(features(), 0.2, 300, "user_paused")
    assert capped.required_ms == 1000
    fast = policy(t_min_ms=600, t_max_ms=500).decide(features(), 0.99, 300, "user_paused")
    assert fast.required_ms == 600


def test_commit_mode_follows_the_state():
    question = features(closing_mark="question")
    paused = policy().decide(question, 0.95, 600, "user_paused")
    assert (paused.action, paused.mode) == ("commit", "confident")
    held = policy().decide(features(), 0.2, 2500, "user_thinking")
    assert (held.action, held.mode, held.hold_reason) == ("commit", "hold_expired", "low_p_end")


def test_calibration_replaces_weights_and_thresholds():
    calibrated = EndOfTurnPolicy(EOT, calibration())
    verdict = calibrated.decide(features(), 0.0, 450, "user_paused")
    assert verdict.p_end == pytest.approx(1 / (1 + np.exp(-10.0)))
    assert (verdict.action, verdict.required_ms) == ("commit", 450)
    assert calibrated.thresholds["t_max_ms"] == EOT.t_max_ms


def test_calibration_fills_missing_weights_and_thresholds_from_the_config():
    weights = {"bias": 10.0, "p_audio": 1.0, "retired_feature": 3.0}
    calibrated = EndOfTurnPolicy(EOT, calibration(weights=weights, thresholds={"t_hold_ms": 1.0}))
    assert calibrated.weights["question"] == EOT.weights["question"]
    assert (calibrated.weights["bias"], calibrated.weights["p_audio"]) == (10.0, 1.0)
    assert "retired_feature" not in calibrated.weights
    assert calibrated.thresholds == policy().thresholds
    assert "t_hold_ms" not in calibrated.thresholds


@pytest.mark.parametrize(
    "stale",
    [{"rule_version": "eot-0"},{"features": ["p_audio", "question", "period"]}],
)
def test_a_calibration_of_another_rule_version_or_feature_set_gives_way_to_the_config(
    stale: dict,
):
    fallback = EndOfTurnPolicy(EOT, calibration(**stale))
    assert fallback.weights == policy().weights
    assert (fallback.thresholds["lo"], fallback.thresholds["hi"]) == (EOT.lo, EOT.hi)


def test_restricting_the_features_zeroes_the_other_weights():
    question = features(closing_mark="question")
    alone = policy().with_features(("p_audio",))
    assert alone.p_end(question, 0.95) == pytest.approx(1 / (1 + np.exp(-(-6.0 + 8.0 * 0.95))))
    assert policy().p_end(question, 0.95) > alone.p_end(question, 0.95)


def test_required_ms_broadcasts_over_a_threshold_grid():
    thresholds = policy().thresholds | {"t_min_ms": np.array([[500.0], [700.0]])}
    required = EndOfTurnPolicy.required_ms(
        np.array([[0.95, 0.95]]),
        np.array([[False, True]]),
        thresholds,
        EOT.hard_cap_ms,
    )
    assert required.tolist() == [[500.0, 900.0], [700.0, 900.0]]
