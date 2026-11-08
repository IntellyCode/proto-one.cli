from pathlib import Path

import pytest

from jarvis.config import JarvisConfig
from jarvis.turns.end_of_turn_policy import EndOfTurnPolicy
from jarvis.turns.pause_replay import PauseReplay
from tests.turns.fakes import pause

DEFAULTS = JarvisConfig.load(Path(__file__).parents[2] / "config" / "jarvis.yaml")
TURNS = DEFAULTS.turns


def replay() -> PauseReplay:
    return PauseReplay(TURNS, EndOfTurnPolicy(TURNS.eot, None), DEFAULTS.words)


def test_hold_recall_reads_the_shared_filler_list():
    samples = [
        pause(
            "user_resumed",
            0.963,
            2000,
            text="the answer is, uhh",
            last_token_class="filler",
            pause_id="P-UHH",
        )
    ]
    report = replay().compare(samples)
    assert (report.baseline_hold_recall, report.policy_hold_recall) == (0.0, 1.0)


def logged():
    return [
        pause(
            "user_resumed",
            0.963,
            2000,
            text="I would like to know the answers and",
            last_token_class="conjunction",
            pause_id="P-AND",
            session="C-1",
        ),
        pause(
            "committed",
            0.95,
            text="what is the plan?",
            last_token_class="question",
            pause_id="P-END",
            session="C-1",
        ),
        pause(
            "committed_then_resumed",
            0.96,
            540,
            text="Hi there.",
            last_token_class="period",
            n_words=2,
            short_utterance=True,
            pause_id="P-HI",
            session="C-2",
        ),
        pause("user_resumed", 0.02, 400, text="the answer is, um", pause_id="P-UM", session="C-2"),
    ]


def test_replay_ticks_both_rules_on_the_logged_cues():
    report = replay().compare(logged())
    assert report.baseline_commit_ms == {
        "P-AND": 300.0,
        "P-END": 300.0,
        "P-HI": 300.0,
        "P-UM": 2500.0,
    }
    assert report.policy_commit_ms == {
        "P-AND": 3000.0,
        "P-END": 600.0,
        "P-HI": 900.0,
        "P-UM": 2500.0,
    }


def test_replay_scores_false_commits_end_silence_and_hold_recall():
    report = replay().compare(logged())
    assert (report.n_samples, report.n_sessions) == (4, 2)
    assert report.baseline_false_commit_rate == pytest.approx(2 / 4)
    assert report.policy_false_commit_rate == 0.0
    assert (report.baseline_median_end_ms, report.policy_median_end_ms) == (300.0, 600.0)
    assert (report.baseline_p90_end_ms, report.policy_p90_end_ms) == (300.0, 600.0)
    assert (report.baseline_hold_recall, report.policy_hold_recall) == (0.5, 1.0)
    low, high = report.difference_ci
    assert -0.5 - 1e-9 <= low <= high <= 0.0


def test_pauses_without_onset_features_are_skipped():
    old = logged()[0].model_copy(update={"pause_id": "P-OLD", "ticks": [{"p_audio": 0.9}]})
    report = replay().compare([old, *logged()[1:]])
    assert report.n_samples == 3
    assert "P-OLD" not in report.policy_commit_ms
    assert report.baseline_hold_recall == 1.0
