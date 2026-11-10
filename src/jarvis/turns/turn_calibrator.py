import asyncio
import itertools
import time
from pathlib import Path

import numpy as np
from loguru import logger

from jarvis.config.eot_config import EotConfig
from jarvis.contracts import PauseRecord
from jarvis.memory.pause_log import PauseLog
from jarvis.turns.calibration_report import CalibrationReport
from jarvis.turns.end_of_turn_policy import RESUME_WINDOW, THRESHOLDS, EndOfTurnPolicy
from jarvis.turns.pause_sample import PauseSample
from jarvis.turns.turn_calibration import TurnCalibration
from jarvis.turns.turn_features import FEATURES

GRID_MS = 50
GRID_P = 0.1
WINDOW_PERCENTILE = 90


class TurnCalibrator:
    """Fits the end-of-turn weights and thresholds from the pause log, in code.

    Each pause with onset features is one sample, a censored commit included as an end, and a
    censored resume is left out. An L2 logistic regression of
    `P(end)` on the `FEATURES` gives every weight. A grid replays every sample: each `t_*`
    threshold named in `eot.bounds` moves in `GRID_MS` steps inside its bound and within
    `max_step_ms` of its current value, and `lo` and `hi` take `GRID_P` steps across `lo_bounds`
    and `hi_bounds`, with `lo` below `hi`. A hold or false commit whose resume silence exceeds the
    replayed requirement counts as a false commit. The chosen point has the lowest median
    required silence on ends among points whose false-commit rate is at most `risk_budget`, or
    the lowest false-commit rate when none is. The current `t_*` values come from the stored
    calibration when it matches `eot.rule_version` and `FEATURES`, and from the config
    otherwise. The resume window moves toward the 90th percentile of the times from a commit to
    the speech that took the turn back, at most `max_step_ms` per run and within
    `resume_bounds_ms`. The calibration is written to `path` only when the log holds
    `min_pauses` samples with `min_resumed` holds and false commits. The pause log is only read.
    """

    def __init__(self, pauses: PauseLog, eot: EotConfig, path: Path):
        self._pauses = pauses
        self._eot = eot
        self._path = path

    async def run(self) -> CalibrationReport:
        """Fits and writes the calibration when the log holds enough samples."""
        records = await self._pauses.all()
        return await asyncio.to_thread(self._calibrate, records)

    def _calibrate(self, records: list[PauseRecord]) -> CalibrationReport:
        from sklearn.linear_model import LogisticRegression

        eot = self._eot
        samples = [s for r in records if (s := PauseSample.from_record(r)) is not None]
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
        current = self._current()
        window = current.pop(RESUME_WINDOW, float(eot.resume_window_ms))
        ranges = self._ranges(current)
        points = np.array(list(itertools.product(*ranges.values()))).reshape(-1, len(ranges))
        names = list(ranges)
        points = points[points[:, names.index("lo")] < points[:, names.index("hi")]]
        grid = current | {name: points[:, [i]] for i, name in enumerate(names)}
        required = EndOfTurnPolicy.required_ms(
            p_end[np.newaxis], short[np.newaxis], grid, eot.hard_cap_ms
        )
        false_rate = (~end & (resume > required)).sum(axis=1) / len(samples)
        median_end = np.median(required[:, end], axis=1)
        feasible = false_rate <= eot.risk_budget
        if feasible.any():
            best = int(np.lexsort((false_rate, np.where(feasible, median_end, np.inf)))[0])
        else:
            best = int(np.lexsort((median_end, false_rate))[0])
        thresholds = current | {name: float(points[best, i]) for i, name in enumerate(names)}
        thresholds[RESUME_WINDOW] = self._window(records, window)
        calibration = TurnCalibration(
            rule_version=eot.rule_version,
            features=list(FEATURES),
            weights=weights,
            thresholds=thresholds,
            n_pauses=len(samples),
            n_resumed=n_resumed,
            fitted_ts=time.time(),
            false_commit_rate=float(false_rate[best]),
        )
        self._path.write_text(calibration.model_dump_json(indent=2))
        logger.info("Calibration written: {}", thresholds)
        return CalibrationReport(
            n_pauses=len(samples), n_resumed=n_resumed, calibration=calibration
        )

    def _current(self) -> dict[str, float]:
        current = {name: float(getattr(self._eot, name)) for name in THRESHOLDS}
        stored = TurnCalibration.load(self._path)
        if stored is None or not stored.matches(self._eot.rule_version):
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
