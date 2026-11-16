import numpy as np

from jarvis.config.turns_config import TurnsConfig
from jarvis.contracts import PauseRecord, TurnState
from jarvis.turns.end_of_turn_policy import EndOfTurnPolicy
from jarvis.turns.pause_sample import PauseSample
from jarvis.turns.replay_report import ReplayReport
from jarvis.turns.turn_features import CLOSING_MARKS

BOOTSTRAP_DRAWS = 2000
SMART_TURN_ALONE = ("p_audio",)
WITH_PUNCTUATION = ("p_audio", *CLOSING_MARKS)


class PauseReplay:
    """Replays Smart Turn alone and Smart Turn plus punctuation over logged pauses.

    Both rules are the given policy with its thresholds: the first weighs `bias` and `p_audio`,
    the second adds the weights of the `CLOSING_MARKS` indicators. Each sample is ticked from
    `silence_enter_ms` in `tick_ms` steps with its first tick's `p_audio` and features, starting
    in `user_paused` and entering `user_thinking` on a hold, until the rule commits; the silence
    at that tick is the replayed commit silence.
    """

    def __init__(self, config: TurnsConfig, policy: EndOfTurnPolicy):
        self._config = config
        self._alone = policy.with_features(SMART_TURN_ALONE)
        self._punctuation = policy.with_features(WITH_PUNCTUATION)

    def compare(self, pauses: list[PauseRecord]) -> ReplayReport:
        """Scores both rules on the samples of `pauses`."""
        samples = [s for r in pauses if (s := PauseSample.from_record(r)) is not None]
        baseline = np.array([self._commit_ms(self._alone, s) for s in samples])
        policy = np.array([self._commit_ms(self._punctuation, s) for s in samples])
        end = np.array([s.label == "end" for s in samples])
        resume = np.array([np.inf if s.resume_ms is None else s.resume_ms for s in samples])
        false_base = ~end & (baseline < resume)
        false_policy = ~end & (policy < resume)
        sessions = [s.session for s in samples]
        groups = [np.flatnonzero(np.array(sessions) == key) for key in dict.fromkeys(sessions)]
        rng = np.random.default_rng(0)
        draws = []
        for _ in range(BOOTSTRAP_DRAWS):
            index = np.concatenate([groups[i] for i in rng.integers(len(groups), size=len(groups))])
            draws.append(false_policy[index].mean() - false_base[index].mean())
        return ReplayReport(
            n_samples=len(samples),
            n_sessions=len(groups),
            baseline_false_commit_rate=float(false_base.mean()),
            policy_false_commit_rate=float(false_policy.mean()),
            baseline_median_end_ms=_percentile(baseline[end], 50),
            policy_median_end_ms=_percentile(policy[end], 50),
            baseline_p90_end_ms=_percentile(baseline[end], 90),
            policy_p90_end_ms=_percentile(policy[end], 90),
            difference_ci=(float(np.percentile(draws, 2.5)), float(np.percentile(draws, 97.5))),
            baseline_commit_ms={
                s.pause_id: float(ms) for s, ms in zip(samples, baseline, strict=True)
            },
            policy_commit_ms={s.pause_id: float(ms) for s, ms in zip(samples, policy, strict=True)},
        )

    def _commit_ms(self, policy: EndOfTurnPolicy, sample: PauseSample) -> float:
        state: TurnState = "user_paused"
        silence_ms = float(self._config.silence_enter_ms)
        while (
            verdict := policy.decide(
                sample.features, sample.p_audio, silence_ms, state, sample.person_id
            )
        ).action != "commit":
            if verdict.action == "hold":
                state = "user_thinking"
            silence_ms += self._config.tick_ms
        return silence_ms


def _percentile(values: np.ndarray, q: float) -> float | None:
    return float(np.percentile(values, q)) if len(values) else None
