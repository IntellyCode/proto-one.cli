from pathlib import Path

import pytest

from jarvis.config import JarvisConfig
from jarvis.turns.end_of_turn_policy import EndOfTurnPolicy
from jarvis.turns.pause_replay import PauseReplay
from tests.turns.fakes import pause
from tests.turns.samples import WORKED_EOT

DEFAULTS = JarvisConfig.load(Path(__file__).parents[2] / "config" / "jarvis.yaml")
TURNS = DEFAULTS.turns.model_copy(
    update={"eot": DEFAULTS.turns.eot.model_copy(update=WORKED_EOT)}
)


def replay() -> PauseReplay:
    return PauseReplay(TURNS, EndOfTurnPolicy(TURNS.eot, None))


def logged():
    return [
        pause("committed", 0.9, text="what is the plan?", pause_id="P-Q", session="C-1"),
        pause("committed", 0.9, text="that is fine.", pause_id="P-END", session="C-2"),
        pause("user_resumed", 0.9, 800, text="what is the plan?", pause_id="P-RES", session="C-1"),
        pause("user_resumed", 0.02, 400, text="the answer is, um", pause_id="P-LOW", session="C-2"),
    ]


def test_replay_ticks_both_rules_on_the_logged_cues():
    report = replay().compare(logged())
    assert report.baseline_commit_ms == {
        "P-Q": 1100.0,
        "P-END": 1100.0,
        "P-RES": 1100.0,
        "P-LOW": 2500.0,
    }
    assert report.policy_commit_ms == {
        "P-Q": 600.0,
        "P-END": 800.0,
        "P-RES": 600.0,
        "P-LOW": 2500.0,
    }


def test_replay_scores_false_commits_and_end_silence():
    report = replay().compare(logged())
    assert (report.n_samples, report.n_sessions) == (4, 2)
    assert report.baseline_false_commit_rate == 0.0
    assert report.policy_false_commit_rate == pytest.approx(1 / 4)
    assert (report.baseline_median_end_ms, report.policy_median_end_ms) == (1100.0, 700.0)
    assert (report.baseline_p90_end_ms, report.policy_p90_end_ms) == (1100.0, pytest.approx(780))
    low, high = report.difference_ci
    assert 0.0 <= low <= high <= 0.5 + 1e-9
