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
from tests.turns.fakes import FakePauseLog, FakeTurnLog, pause, turn
from tests.turns.samples import WORKED_EOT

DEFAULTS = JarvisConfig.load(Path(__file__).parents[2] / "config" / "jarvis.yaml")
EOT = DEFAULTS.turns.eot.model_copy(update=WORKED_EOT)


def owner_turns(*spans: tuple[float, float]) -> FakeTurnLog:
    """Returns a turn log holding one owner turn of content per `(t_start, t_end)` span."""
    log = FakeTurnLog()
    for i, (start, end) in enumerate(spans):
        log.records.append(
            turn("C-1", "and then the second part of it").model_copy(
                update={"turn_id": f"T-{i}", "t_start": start, "t_end": end, "person_id": "owner"}
            )
        )
    return log


TURNS = owner_turns((999.0, 1010.0))


def calibrator(records: list[PauseRecord], path: Path, eot=EOT, turns=TURNS) -> TurnCalibrator:
    return TurnCalibrator(FakePauseLog(records), turns, eot, path)


def synthetic_log(n_ends: int, n_holds: int, seed: int = 0) -> list[PauseRecord]:
    """Returns a pause log with a known resume distribution.

    Ends score high on Smart Turn and close with a question mark, a full stop or nothing. Holds
    score low and resume within 0.3-2.0 s; every fifth one is a false commit within 0.3-1.6 s
    and trails a comma.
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
                rng.uniform(300, 2000 if i % 5 else 1600),
                text="so the answer is" + ("," if i % 5 == 0 else ""),
                pause_id=f"P-H{i:03d}",
                session=f"C-{i % 4}",
            )
        )
    return records


async def test_fit_grids_every_threshold_inside_its_bounds(tmp_path: Path):
    path = tmp_path / "turn_calibration.json"
    report = await calibrator(synthetic_log(150, 50), path).run()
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
    assert stored.false_commit_rate <= EOT.false_commit_band[1]
    assert (stored.n_pauses, stored.n_resumed) == (200, 50)


def stored_file(path: Path, **overrides: object):
    fields = {
        "rule_version": EOT.rule_version,
        "features": list(FEATURES),
        "weights": dict.fromkeys(["bias", *FEATURES], 0.0),
        "thresholds": {"t_min_ms": 850.0},
        "persons": {},
        "n_pauses": 150,
        "n_resumed": 20,
        "fitted_ts": 0.0,
        "false_commit_rate": 0.0,
    }
    path.write_text(json.dumps(fields | overrides))


async def test_the_matching_stored_calibration_is_the_starting_point(tmp_path: Path):
    path = tmp_path / "turn_calibration.json"
    stored_file(path)
    report = await calibrator(synthetic_log(150, 50), path).run()
    assert 700 <= report.calibration.thresholds["t_min_ms"] <= 900


async def test_a_calibration_of_another_rule_version_gives_way_to_the_config(tmp_path: Path):
    path = tmp_path / "turn_calibration.json"
    stored_file(path, rule_version="eot-0")
    report = await calibrator(synthetic_log(150, 50), path).run()
    assert abs(report.calibration.thresholds["t_min_ms"] - EOT.t_min_ms) <= EOT.max_step_ms


@pytest.mark.parametrize(("n_ends", "n_holds"), [(130, 19), (180, 19), (100, 49)])
async def test_too_few_samples_write_nothing(tmp_path: Path, n_ends: int, n_holds: int):
    path = tmp_path / "turn_calibration.json"
    report = await calibrator(synthetic_log(n_ends, n_holds), path).run()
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
    log = censored_ends + old + records[20:150] + censored_resumes + records[160:]
    report = await calibrator(log, tmp_path / "c.json").run()
    assert (report.n_pauses, report.n_resumed, report.calibration.n_pauses) == (180, 40, 180)


async def test_false_commits_past_the_window_widen_it_by_one_step(tmp_path: Path):
    records = [
        record.model_copy(update={"ended_ts": record.ticks[-1]["ts"] + 1.66})
        if record.outcome == "committed_then_resumed"
        else record
        for record in synthetic_log(150, 50)
    ]
    path = tmp_path / "turn_calibration.json"
    report = await calibrator(records, path).run()
    window = report.calibration.thresholds["resume_window_ms"]
    assert window == EOT.resume_window_ms + EOT.max_step_ms
    policy = EndOfTurnPolicy(EOT, TurnCalibration.load(path))
    assert policy.resume_window_ms == window
    assert "resume_window_ms" not in policy.thresholds
    assert EndOfTurnPolicy(EOT, None).resume_window_ms == EOT.resume_window_ms


def held_log(n_long: int, long_ms: float, person: str | None = None) -> list[PauseRecord]:
    """Returns 150 ends and 50 holds, `n_long` of them resuming at `long_ms` and the rest at 500.

    Each record of `person` carries the turn id `T-<person>`.
    """
    records = [
        pause("committed", 0.95, text="what is the plan?", pause_id=f"P-E{i:03d}")
        for i in range(150)
    ]
    records += [
        pause(
            "user_resumed",
            0.05,
            long_ms if i < n_long else 500.0,
            text="so the answer is",
            pause_id=f"P-H{i:03d}",
        )
        for i in range(50)
    ]
    if person is not None:
        records = [r.model_copy(update={"turn_id": f"T-{person}"}) for r in records]
    return records


@pytest.mark.parametrize(
    ("n_long", "move"),
    [(8, "stay"), (16, "rise"), (0, "fall")],
)
async def test_the_waits_follow_the_false_commit_band(tmp_path: Path, n_long: int, move: str):
    path = tmp_path / "turn_calibration.json"
    stored_file(path, thresholds={"t_min_ms": 700.0, "t_max_ms": 2300.0})
    report = await calibrator(held_log(n_long, 2400.0), path).run()
    thresholds = report.calibration.thresholds
    if move == "stay":
        assert (thresholds["t_min_ms"], thresholds["t_max_ms"]) == (700.0, 2300.0)
        assert report.calibration.false_commit_rate == pytest.approx(0.04)
    elif move == "rise":
        assert thresholds["t_max_ms"] >= 2400.0
    else:
        assert thresholds["t_min_ms"] < 700.0
    assert report.calibration.false_commit_rate <= EOT.false_commit_band[1]


async def test_the_fit_reads_the_named_rule_versions_inside_the_window(tmp_path: Path):
    records = synthetic_log(150, 50)
    stale = [r.model_copy(update={"rule_version": "eot-0"}) for r in records[:30]]
    old = [
        r.model_copy(update={"started_ts": r.started_ts - 15 * 86_400, "pause_id": f"O-{i}"})
        for i, r in enumerate(records[30:60])
    ]
    report = await calibrator(records + stale + old, tmp_path / "c.json").run()
    assert report.n_pauses == 200


async def test_each_speaker_is_pooled_toward_the_shared_fit_by_sample_count(tmp_path: Path):
    turns = owner_turns((999.0, 1010.0))
    turns.records.append(
        turn("C-1").model_copy(
            update={"turn_id": "T-PN-7", "t_start": 980.0, "t_end": 990.0, "person_id": "PN-7"}
        )
    )
    records = synthetic_log(150, 50) + held_log(10, 2600.0, "PN-7")[140:170]
    fits = {}
    for prior in (0.0, 30.0):
        eot = EOT.model_copy(update={"person_prior_pauses": prior})
        path = tmp_path / f"{prior}.json"
        fits[prior] = (await calibrator(records, path, eot, turns).run()).calibration
    own, pooled = fits[0.0].persons["PN-7"], fits[30.0].persons["PN-7"]
    shared = fits[30.0].thresholds
    assert own["t_max_ms"] > shared["t_max_ms"]
    for name in ("t_min_ms", "t_max_ms", "t_short_utterance_ms", "lo", "hi"):
        assert pooled[name] == pytest.approx((30 * own[name] + 30 * shared[name]) / 60)
    policy = EndOfTurnPolicy(EOT, fits[30.0])
    assert policy.thresholds_for("PN-7") == pooled
    assert policy.thresholds_for("PN-unknown") == policy.thresholds
