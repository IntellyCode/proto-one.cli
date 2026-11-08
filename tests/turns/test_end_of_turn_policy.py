from pathlib import Path

import numpy as np
import pytest

from jarvis.config import JarvisConfig
from jarvis.turns.end_of_turn_policy import EndOfTurnPolicy
from jarvis.turns.turn_calibration import TurnCalibration
from tests.turns.fakes import features

EOT = JarvisConfig.load(Path(__file__).parents[2] / "config" / "jarvis.yaml").turns.eot


def policy(**overrides: object) -> EndOfTurnPolicy:
    return EndOfTurnPolicy(EOT.model_copy(update=overrides), None)


@pytest.mark.parametrize(
    ("p_audio", "overrides", "required"),
    [
        (0.95, {"last_token_class": "question"}, 600),
        (0.96, {"last_token_class": "period", "n_words": 2, "short_utterance": True}, 900),
        (0.93, {"last_token_class": "period"}, 600),
        (0.69, {"last_token_class": "period"}, 1051),
        (0.96, {"last_token_class": "conjunction"}, 3000),
        (0.006, {"last_token_class": "conjunction"}, 3000),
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
    p_end = policy().p_end(features(last_token_class="question"), 0.95)
    assert p_end == pytest.approx(1 / (1 + np.exp(-(-6.0 + 8.0 * 0.95 + 1.0))))


@pytest.mark.parametrize("token_class", ["filler", "conjunction", "preposition"])
def test_lexical_hold_sets_t_hold_and_its_reason(token_class: str):
    verdict = policy().decide(features(last_token_class=token_class), 0.99, 300, "user_paused")
    assert (verdict.action, verdict.hold_reason) == ("hold", token_class)
    assert verdict.required_ms == EOT.t_hold_ms


def test_low_p_end_holds_at_t_max():
    verdict = policy().decide(features(), 0.2, 300, "user_paused")
    assert (verdict.action, verdict.hold_reason) == ("hold", "low_p_end")
    assert verdict.p_end < EOT.lo
    assert verdict.required_ms == EOT.t_max_ms


def test_high_p_end_waits_without_a_hold_until_the_requirement():
    verdict = policy().decide(features(last_token_class="question"), 0.99, 500, "user_paused")
    assert (verdict.action, verdict.mode, verdict.hold_reason) == ("wait", None, None)
    assert verdict.required_ms == EOT.t_min_ms


def test_short_utterance_raises_the_requirement():
    short = features(last_token_class="question", n_words=2, short_utterance=True)
    verdict = policy().decide(short, 0.99, 700, "user_paused")
    assert verdict.required_ms == EOT.t_short_utterance_ms
    assert verdict.action == "wait"


def test_requirement_lies_between_t_min_and_the_hard_cap():
    long_hold = policy(t_hold_ms=9000).decide(
        features(last_token_class="filler"), 0.5, 300, "user_paused"
    )
    assert long_hold.required_ms == EOT.hard_cap_ms
    fast = policy(t_min_ms=600, t_max_ms=500).decide(features(), 0.99, 300, "user_paused")
    assert fast.required_ms == 600


def test_commit_mode_follows_the_state():
    question = features(last_token_class="question")
    paused = policy().decide(question, 0.95, 600, "user_paused")
    assert (paused.action, paused.mode) == ("commit", "confident")
    held = policy().decide(features(last_token_class="conjunction"), 0.95, 3000, "user_thinking")
    assert (held.action, held.mode, held.hold_reason) == ("commit", "hold_expired", "conjunction")


def test_calibration_replaces_weights_and_thresholds():
    weights = dict.fromkeys(EOT.weights, 0.0) | {"bias": 10.0}
    calibration = TurnCalibration(
        weights=weights,
        thresholds={"t_min_ms": 450.0},
        n_pauses=200,
        n_resumed=40,
        fitted_ts=0.0,
        false_commit_rate=0.04,
    )
    calibrated = EndOfTurnPolicy(EOT, calibration)
    verdict = calibrated.decide(features(), 0.0, 450, "user_paused")
    assert verdict.p_end == pytest.approx(1 / (1 + np.exp(-10.0)))
    assert (verdict.action, verdict.required_ms) == ("commit", 450)
    assert calibrated.thresholds["t_max_ms"] == EOT.t_max_ms


def test_required_ms_broadcasts_over_a_threshold_grid():
    thresholds = policy().thresholds | {"t_min_ms": np.array([[500.0], [700.0]])}
    required = EndOfTurnPolicy.required_ms(
        np.array([[0.95, 0.95]]),
        np.array([[False, True]]),
        np.array([[False, False]]),
        thresholds,
        EOT.hard_cap_ms,
    )
    assert required.tolist() == [[500.0, 3000.0], [700.0, 3000.0]]
