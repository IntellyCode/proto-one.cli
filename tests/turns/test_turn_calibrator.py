import json
from pathlib import Path

import numpy as np
import pytest

from jarvis.config import JarvisConfig
from jarvis.contracts import PauseRecord
from jarvis.turns.end_of_turn_policy import EndOfTurnPolicy
from jarvis.turns.turn_calibration import TurnCalibration
from jarvis.turns.turn_calibrator import TurnCalibrator
from jarvis.turns.turn_features import FEATURES
from tests.turns.fakes import FakePauseLog, pause
from tests.turns.samples import WORKED_EOT

DEFAULTS = JarvisConfig.load(Path(__file__).parents[2] / "config" / "jarvis.yaml")
EOT = DEFAULTS.turns.eot.model_copy(update=WORKED_EOT)


def synthetic_log(n_ends: int, n_holds: int, seed: int = 0) -> list[PauseRecord]:
    """Returns a pause log with a known resume distribution.

    Ends score high on Smart Turn and close with a question mark, a full stop or nothing. Holds
    score low and resume within 0.3-2.0 s; every fifth one trails a comma.
    """
    rng = np.random.default_rng(seed)
    records = []
    for i in range(n_ends):
        records.append(
            pause(
                "committed",
                rng.uniform(0.85, 0.99),
                text="what is the plan" + ["?", ".", ""][i % 3],
                pause_id=f"P-E{i:03d}",
                session=f"C-{i % 4}",
            )
        )
    for i in range(n_holds):
        records.append(
            pause(
                "user_resumed" if i % 5 else "committed_then_resumed",
                rng.uniform(0.01, 0.3),
                rng.uniform(300, 2000),
                text="so the answer is" + ("," if i % 5 == 0 else ""),
                pause_id=f"P-H{i:03d}",
                session=f"C-{i % 4}",
            )
        )
    return records


async def test_fit_grids_every_threshold_inside_its_bounds(tmp_path: Path):
    path = tmp_path / "turn_calibration.json"
    report = await TurnCalibrator(FakePauseLog(synthetic_log(150, 50)), EOT, path).run()
    assert (report.n_pauses, report.n_resumed) == (200, 50)
    stored = TurnCalibration.load(path)
    assert stored == report.calibration
    for name, (low, high) in EOT.bounds.items():
        if name == "t_hold_ms":
            assert name not in stored.thresholds
            continue
        value = stored.thresholds[name]
        assert low <= value <= high
        assert abs(value - getattr(EOT, name)) <= EOT.max_step_ms
    lo, hi = stored.thresholds["lo"], stored.thresholds["hi"]
    assert EOT.lo_bounds[0] <= lo <= EOT.lo_bounds[1]
    assert EOT.hi_bounds[0] <= hi <= EOT.hi_bounds[1]
    assert lo < hi
    assert (stored.rule_version, stored.features) == (EOT.rule_version, list(FEATURES))
    assert set(stored.weights) == {"bias", *FEATURES}
    assert stored.weights["p_audio"] > 0
    assert stored.false_commit_rate <= EOT.risk_budget
    assert (stored.n_pauses, stored.n_resumed) == (200, 50)


def stored_file(path: Path, **overrides: object):
    fields = {
        "rule_version": EOT.rule_version,
        "features": list(FEATURES),
        "weights": dict.fromkeys(["bias", *FEATURES], 0.0),
        "thresholds": {"t_min_ms": 850.0},
        "n_pauses": 150,
        "n_resumed": 20,
        "fitted_ts": 0.0,
        "false_commit_rate": 0.0,
    }
    path.write_text(json.dumps(fields | overrides))


async def test_the_matching_stored_calibration_is_the_starting_point(tmp_path: Path):
    path = tmp_path / "turn_calibration.json"
    stored_file(path)
    report = await TurnCalibrator(FakePauseLog(synthetic_log(150, 50)), EOT, path).run()
    assert 700 <= report.calibration.thresholds["t_min_ms"] <= 900


async def test_a_calibration_of_another_rule_version_gives_way_to_the_config(tmp_path: Path):
    path = tmp_path / "turn_calibration.json"
    stored_file(path, rule_version="eot-0")
    report = await TurnCalibrator(FakePauseLog(synthetic_log(150, 50)), EOT, path).run()
    assert abs(report.calibration.thresholds["t_min_ms"] - EOT.t_min_ms) <= EOT.max_step_ms


async def test_a_calibration_file_without_a_rule_version_reads_as_absent(tmp_path: Path):
    path = tmp_path / "turn_calibration.json"
    path.write_text(json.dumps({"weights": {"bias": 1.0}, "thresholds": {"t_min_ms": 850.0}}))
    assert TurnCalibration.load(path) is None
    assert TurnCalibration.load(tmp_path / "absent.json") is None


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


async def test_censored_ends_count_while_censored_resumes_and_featureless_pauses_are_left_out(
    tmp_path: Path,
):
    records = synthetic_log(150, 50)
    censored_ends = [r.model_copy(update={"censored": True}) for r in records[:10]]
    old = [
        r.model_copy(update={"ticks": [{"silence_ms": 300.0, "p_audio": 0.9}]})
        for r in records[10:20]
    ]
    censored_resumes = [r.model_copy(update={"censored": True}) for r in records[150:160]]
    log = FakePauseLog(censored_ends + old + records[20:150] + censored_resumes + records[160:])
    report = await TurnCalibrator(log, EOT, tmp_path / "c.json").run()
    assert (report.n_pauses, report.n_resumed, report.calibration.n_pauses) == (180, 40, 180)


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
