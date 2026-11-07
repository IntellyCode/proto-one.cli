import json
from pathlib import Path

import numpy as np
import pytest

from jarvis.config import JarvisConfig
from jarvis.contracts import PauseRecord
from jarvis.turns.end_of_turn_policy import EndOfTurnPolicy
from jarvis.turns.turn_calibration import TurnCalibration
from jarvis.turns.turn_calibrator import TurnCalibrator
from tests.turns.fakes import FakePauseLog, pause

EOT = JarvisConfig.load(Path(__file__).parents[2] / "config" / "jarvis.yaml").turns.eot


def synthetic_log(n_ends: int, n_holds: int, seed: int = 0) -> list[PauseRecord]:
    """Returns a pause log with a known resume distribution.

    Ends score high on Smart Turn. Half the holds trail a conjunction with resumes uniform in
    0.5-3.2 s; the other half score low and resume within 0.3-2.0 s.
    """
    rng = np.random.default_rng(seed)
    records = []
    for i in range(n_ends):
        token_class = ["question", "period", "other"][i % 3]
        records.append(
            pause(
                "committed",
                rng.uniform(0.85, 0.99),
                last_token_class=token_class,
                pause_id=f"P-E{i:03d}",
                session=f"C-{i % 4}",
            )
        )
    for i in range(n_holds):
        lexical = i % 2 == 0
        records.append(
            pause(
                "user_resumed" if i % 5 else "committed_then_resumed",
                rng.uniform(0.6, 0.97) if lexical else rng.uniform(0.01, 0.3),
                rng.uniform(500, 3200) if lexical else rng.uniform(300, 2000),
                last_token_class="conjunction" if lexical else "other",
                pause_id=f"P-H{i:03d}",
                session=f"C-{i % 4}",
            )
        )
    return records


async def test_fit_moves_each_threshold_inside_its_step_and_bound(tmp_path: Path):
    path = tmp_path / "turn_calibration.json"
    report = await TurnCalibrator(FakePauseLog(synthetic_log(150, 50)), EOT, path).run()
    assert (report.n_pauses, report.n_resumed) == (200, 50)
    stored = TurnCalibration.load(path)
    assert stored == report.calibration
    for name, (low, high) in EOT.bounds.items():
        value = stored.thresholds[name]
        assert low <= value <= high
        assert abs(value - getattr(EOT, name)) <= EOT.max_step_ms
    assert (stored.thresholds["lo"], stored.thresholds["hi"]) == (EOT.lo, EOT.hi)
    assert set(stored.weights) == set(EOT.weights)
    assert stored.weights["p_audio"] > 0
    assert stored.false_commit_rate <= EOT.risk_budget
    assert (stored.n_pauses, stored.n_resumed) == (200, 50)


async def test_t_hold_stays_above_the_ninetieth_percentile_of_hold_word_resumes(tmp_path: Path):
    records = synthetic_log(150, 50)
    resumes = [
        (r.ended_ts - r.started_ts) * 1000
        for r in records
        if r.outcome != "committed" and r.ticks[0]["features"]["last_token_class"] != "other"
    ]
    path = tmp_path / "turn_calibration.json"
    report = await TurnCalibrator(FakePauseLog(records), EOT, path).run()
    floor = np.percentile(resumes, 90)
    assert report.calibration.thresholds["t_hold_ms"] >= min(floor, EOT.t_hold_ms + 150)


async def test_the_stored_calibration_is_the_starting_point(tmp_path: Path):
    path = tmp_path / "turn_calibration.json"
    path.write_text(
        json.dumps(
            {
                "weights": EOT.weights,
                "thresholds": {"t_min_ms": 850.0},
                "n_pauses": 150,
                "n_resumed": 20,
                "fitted_ts": 0.0,
                "false_commit_rate": 0.0,
            }
        )
    )
    report = await TurnCalibrator(FakePauseLog(synthetic_log(150, 50)), EOT, path).run()
    assert 700 <= report.calibration.thresholds["t_min_ms"] <= 900


@pytest.mark.parametrize(("n_ends", "n_holds"), [(130, 19), (180, 19), (100, 49)])
async def test_too_few_samples_write_nothing(tmp_path: Path, n_ends: int, n_holds: int):
    path = tmp_path / "turn_calibration.json"
    report = await TurnCalibrator(FakePauseLog(synthetic_log(n_ends, n_holds)), EOT, path).run()
    assert (report.n_pauses, report.n_resumed, report.calibration) == (
        n_ends + n_holds,
        n_holds,
        None,
    )
    assert not path.exists()


async def test_censored_and_featureless_pauses_are_left_out(tmp_path: Path):
    records = synthetic_log(150, 50)
    censored = [r.model_copy(update={"censored": True}) for r in records[:10]]
    old = [
        r.model_copy(update={"ticks": [{"silence_ms": 300.0, "p_audio": 0.9}]})
        for r in records[10:20]
    ]
    log = FakePauseLog(censored + old + records[20:])
    report = await TurnCalibrator(log, EOT, tmp_path / "c.json").run()
    assert (report.n_pauses, report.n_resumed, report.calibration.n_pauses) == (180, 50, 180)


async def test_false_commits_past_the_window_widen_it_by_one_step(tmp_path: Path):
    records = [
        record.model_copy(update={"ended_ts": record.ticks[-1]["ts"] + 1.66})
        if record.outcome == "committed_then_resumed"
        else record
        for record in synthetic_log(150, 50)
    ]
    path = tmp_path / "turn_calibration.json"
    report = await TurnCalibrator(FakePauseLog(records), EOT, path).run()
    window = report.calibration.thresholds["resume_window_ms"]
    assert window == EOT.resume_window_ms + EOT.max_step_ms
    policy = EndOfTurnPolicy(EOT, TurnCalibration.load(path))
    assert policy.resume_window_ms == window
    assert "resume_window_ms" not in policy.thresholds
    assert EndOfTurnPolicy(EOT, None).resume_window_ms == EOT.resume_window_ms
