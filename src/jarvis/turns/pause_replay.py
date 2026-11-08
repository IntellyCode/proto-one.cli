from collections.abc import Callable

import numpy as np

from jarvis.config.turns_config import TurnsConfig
from jarvis.config.words_config import WordsConfig
from jarvis.contracts import PauseRecord, TurnState
from jarvis.turns.end_of_turn_policy import EndOfTurnPolicy
from jarvis.turns.eot_verdict import EotVerdict
from jarvis.turns.fusion_inputs import FusionInputs
from jarvis.turns.fusion_rule import FusionRule
from jarvis.turns.fusion_verdict import FusionVerdict
from jarvis.turns.pause_sample import PauseSample
from jarvis.turns.replay_report import ReplayReport

BOOTSTRAP_DRAWS = 2000

type Decide = Callable[[float, TurnState], FusionVerdict | EotVerdict]


class PauseReplay:
    """Replays the fusion-rule baseline and the end-of-turn policy over logged pauses.

    Each sample is ticked from `silence_enter_ms` in `tick_ms` steps with its first tick's
    `p_audio`, features and face, starting in `user_paused` and entering `user_thinking` on a
    hold, until the rule commits; the silence at that tick is the replayed commit silence.
    """

    def __init__(self, config: TurnsConfig, policy: EndOfTurnPolicy, words: WordsConfig):
        self._config = config
        self._fusion = FusionRule(config)
        self._policy = policy
        self._hold_recall_words = frozenset(words.filler) | frozenset(words.conjunction)

    def compare(self, pauses: list[PauseRecord]) -> ReplayReport:
        """Scores both rules on the samples of `pauses`."""
        samples = [s for r in pauses if (s := PauseSample.from_record(r)) is not None]
        baseline = np.array([self._commit_ms(self._baseline(s)) for s in samples])
        policy = np.array([self._commit_ms(self._policy_decide(s)) for s in samples])
        end = np.array([s.label == "end" for s in samples])
        resume = np.array([np.inf if s.resume_ms is None else s.resume_ms for s in samples])
        recall = ~end & np.array([s.last_word in self._hold_recall_words for s in samples])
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
            baseline_hold_recall=_share(~false_base[recall]),
            policy_hold_recall=_share(~false_policy[recall]),
            difference_ci=(float(np.percentile(draws, 2.5)), float(np.percentile(draws, 97.5))),
            baseline_commit_ms={
                s.pause_id: float(ms) for s, ms in zip(samples, baseline, strict=True)
            },
            policy_commit_ms={s.pause_id: float(ms) for s, ms in zip(samples, policy, strict=True)},
        )

    def _baseline(self, sample: PauseSample) -> Decide:
        def decide(silence_ms: float, state: TurnState) -> FusionVerdict:
            inputs = FusionInputs(
                silence_ms=silence_ms,
                p_audio=sample.p_audio,
                face=sample.face,
                state=state,
                n_words=sample.features.n_words,
            )
            return self._fusion.decide(inputs)

        return decide

    def _policy_decide(self, sample: PauseSample) -> Decide:
        def decide(silence_ms: float, state: TurnState) -> EotVerdict:
            return self._policy.decide(sample.features, sample.p_audio, silence_ms, state)

        return decide

    def _commit_ms(self, decide: Decide) -> float:
        state: TurnState = "user_paused"
        silence_ms = float(self._config.silence_enter_ms)
        while (verdict := decide(silence_ms, state)).action != "commit":
            if verdict.action == "hold":
                state = "user_thinking"
            silence_ms += self._config.tick_ms
        return silence_ms


def _percentile(values: np.ndarray, q: float) -> float | None:
    return float(np.percentile(values, q)) if len(values) else None


def _share(flags: np.ndarray) -> float | None:
    return float(flags.mean()) if len(flags) else None
