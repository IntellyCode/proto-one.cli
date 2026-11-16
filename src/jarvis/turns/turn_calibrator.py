import asyncio
import itertools
import time
from pathlib import Path

import numpy as np
from loguru import logger

from jarvis.config.eot_config import EotConfig
from jarvis.contracts import PauseRecord, TurnRecord
from jarvis.memory.pause_log import PauseLog
from jarvis.memory.turn_log import TurnLog
from jarvis.turns.calibration_report import CalibrationReport
from jarvis.turns.end_of_turn_policy import RESUME_WINDOW, THRESHOLDS, EndOfTurnPolicy
from jarvis.turns.pause_labeller import PauseLabeller
from jarvis.turns.turn_calibration import TurnCalibration
from jarvis.turns.turn_features import FEATURES

GRID_MS = 50
GRID_P = 0.1
WINDOW_PERCENTILE = 90
DAY_S = 86_400


class TurnCalibrator:
    """Fits the end-of-turn weights and thresholds from the pause log, in code.

    The fit reads the pauses of `fit_rule_versions` that start within `fit_window_days` of the
    latest one, and the user voice turns of that span. `PauseLabeller` turns each pause with onset
    features into a sample with its speaker, a censored commit included as an end, and a censored
    resume is left out. An L2 logistic regression of `P(end)` on the `FEATURES` gives every
    weight. A grid replays the samples: each `t_*` threshold named in `eot.bounds` moves in
    `GRID_MS` steps inside its bound and within `max_step_ms` of its current value, and `lo` and
    `hi` take `GRID_P` steps across `lo_bounds` and `hi_bounds`, with `lo` below `hi`. A hold or
    false commit whose resume silence exceeds the replayed requirement counts as a false commit.
    When the current thresholds replay inside `false_commit_band` they stay; otherwise the chosen
    point has the lowest median required silence on ends among points whose false-commit rate is
    at most the band's top, or the lowest false-commit rate when none is. The shared fit replays
    every sample. Each speaker with an end sample gets the same replay over their own samples,
    starting from their stored thresholds or the shared fit; thresholds that move are pooled
    toward the shared fit as `(n * own + k * shared) / (n + k)` over their `n` samples, with
    `k` the `person_prior_pauses`. The current `t_*` values come from the stored calibration
    when it matches `eot.rule_version` and `FEATURES`, and from the config otherwise. The resume
    window moves toward the 90th percentile of the times from a commit to the speech that took
    the turn back, at most `max_step_ms` per run and within `resume_bounds_ms`. The calibration
    is written to `path` only when the log holds `min_pauses` samples with `min_resumed` holds
    and false commits. The pause log and the turn log are only read.
    """

    def __init__(self, pauses: PauseLog, turns: TurnLog, eot: EotConfig, path: Path):
        self._pauses = pauses
        self._turns = turns
        self._eot = eot
        self._path = path

    async def run(self) -> CalibrationReport:
        """Fits and writes the calibration when the log holds enough samples."""
        eot = self._eot
        records = [r for r in await self._pauses.all() if r.rule_version in eot.fit_rule_versions]
        since = max((r.started_ts for r in records), default=0.0) - eot.fit_window_days * DAY_S
        records = [r for r in records if r.started_ts >= since]
        turns = await self._turns.since(since)
        return await asyncio.to_thread(self._calibrate, records, turns)

    def _calibrate(self, records: list[PauseRecord], turns: list[TurnRecord]) -> CalibrationReport:
        from sklearn.linear_model import LogisticRegression

        eot = self._eot
        stored = TurnCalibration.load(self._path)
        if stored is not None and not stored.matches(eot.rule_version):
            stored = None
        current = self._current(stored)
        window = current.pop(RESUME_WINDOW, float(eot.resume_window_ms))
        samples = PauseLabeller(turns, window).samples(records)
        n_resumed = sum(s.label != "end" for s in samples)
        if len(samples) < eot.min_pauses or n_resumed < eot.min_resumed:
            logger.info("Calibration skipped: {} pauses, {} resumed", len(samples), n_resumed)
            return CalibrationReport(n_pauses=len(samples), n_resumed=n_resumed, calibration=None)
        x = np.array([[s.p_audio, *s.features.values().values()] for s in samples])
        end = np.array([s.label == "end" for s in samples])
        model = LogisticRegression(max_iter=1000).fit(x, end)
        weights = {"bias": float(model.intercept_[0])}
        weights |= {name: float(w) for name, w in zip(FEATURES, model.coef_[0], strict=True)}
        p_end = model.predict_proba(x)[:, 1]
        short = np.array([s.features.short_utterance for s in samples])
        resume = np.array([np.inf if s.resume_ms is None else s.resume_ms for s in samples])
        false_rate = self._rate(p_end, short, resume, end, current)
        thresholds = dict(current)
        if not self._in_band(false_rate):
            thresholds, false_rate = self._fit(p_end, short, resume, end, current)
        speakers = [s.person_id for s in samples]
        k = eot.person_prior_pauses
        persons = {}
        for person in dict.fromkeys(speakers):
            mine = np.array([speaker == person for speaker in speakers])
            if not end[mine].any():
                continue
            start = thresholds | (stored.persons.get(person, {}) if stored is not None else {})
            arrays = (p_end[mine], short[mine], resume[mine], end[mine])
            if self._in_band(self._rate(*arrays, start)):
                persons[person] = start
                continue
            own, _ = self._fit(*arrays, start)
            n = int(mine.sum())
            persons[person] = {
                name: (n * own[name] + k * thresholds[name]) / (n + k) for name in thresholds
            }
        thresholds[RESUME_WINDOW] = self._window(records, window)
        calibration = TurnCalibration(
            rule_version=eot.rule_version,
            features=list(FEATURES),
            weights=weights,
            thresholds=thresholds,
            persons=persons,
            n_pauses=len(samples),
            n_resumed=n_resumed,
            fitted_ts=time.time(),
            false_commit_rate=false_rate,
        )
        self._path.write_text(calibration.model_dump_json(indent=2))
        logger.info("Calibration written: {}; persons {}", thresholds, persons)
        return CalibrationReport(
            n_pauses=len(samples), n_resumed=n_resumed, calibration=calibration
        )

    def _fit(
        self,
        p_end: np.ndarray,
        short: np.ndarray,
        resume: np.ndarray,
        end: np.ndarray,
        current: dict[str, float],
    ) -> tuple[dict[str, float], float]:
        """Returns the thresholds the replay of these samples chooses, with their false rate."""
        eot = self._eot
        high = eot.false_commit_band[1]
        ranges = self._ranges(current)
        points = np.array(list(itertools.product(*ranges.values()))).reshape(-1, len(ranges))
        names = list(ranges)
        points = points[points[:, names.index("lo")] < points[:, names.index("hi")]]
        grid = current | {name: points[:, [i]] for i, name in enumerate(names)}
        required = EndOfTurnPolicy.required_ms(
            p_end[np.newaxis], short[np.newaxis], grid, eot.hard_cap_ms
        )
        false_rate = (~end & (resume > required)).sum(axis=1) / len(end)
        median_end = np.median(required[:, end], axis=1)
        feasible = false_rate <= high
        if feasible.any():
            best = int(np.lexsort((false_rate, np.where(feasible, median_end, np.inf)))[0])
        else:
            best = int(np.lexsort((median_end, false_rate))[0])
        chosen = current | {name: float(points[best, i]) for i, name in enumerate(names)}
        return chosen, float(false_rate[best])

    def _rate(
        self,
        p_end: np.ndarray,
        short: np.ndarray,
        resume: np.ndarray,
        end: np.ndarray,
        thresholds: dict[str, float],
    ) -> float:
        """Returns the replayed false-commit rate of these samples at `thresholds`."""
        required = EndOfTurnPolicy.required_ms(p_end, short, thresholds, self._eot.hard_cap_ms)
        return float((~end & (resume > required)).mean())

    def _in_band(self, rate: float) -> bool:
        low, high = self._eot.false_commit_band
        return low <= rate <= high

    def _current(self, stored: TurnCalibration | None) -> dict[str, float]:
        current = {name: float(getattr(self._eot, name)) for name in THRESHOLDS}
        if stored is None:
            return current
        known = (*THRESHOLDS, RESUME_WINDOW)
        return current | {name: v for name, v in stored.thresholds.items() if name in known}

    def _window(self, records: list[PauseRecord], current: float) -> float:
        gaps = [
            (record.ended_ts - record.ticks[-1]["ts"]) * 1000
            for record in records
            if record.outcome == "committed_then_resumed" and record.ticks
        ]
        if not gaps:
            return current
        step = self._eot.max_step_ms
        target = float(np.percentile(gaps, WINDOW_PERCENTILE))
        low, high = self._eot.resume_bounds_ms
        return float(np.clip(np.clip(target, current - step, current + step), low, high))

    def _ranges(self, current: dict[str, float]) -> dict[str, np.ndarray]:
        eot = self._eot
        ranges = {}
        for name, (low, high) in eot.bounds.items():
            if name in THRESHOLDS:
                steps = current[name] + np.arange(-eot.max_step_ms, eot.max_step_ms + 1, GRID_MS)
                ranges[name] = steps[(steps >= low) & (steps <= high)]
        for name, (low, high) in {"lo": eot.lo_bounds, "hi": eot.hi_bounds}.items():
            ranges[name] = np.round(np.arange(low, high + GRID_P / 2, GRID_P), 6)
        return ranges
