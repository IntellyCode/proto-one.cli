import asyncio

from jarvis.config.turns_config import TurnsConfig
from jarvis.contracts import HoldReason, SpeechInputPort, Token, TurnState, TurnView
from jarvis.turns.end_of_turn_policy import EndOfTurnPolicy
from jarvis.turns.eot_verdict import EotVerdict
from jarvis.turns.feature_extractor import FeatureExtractor
from jarvis.turns.pause_recorder import PauseRecorder
from jarvis.turns.smart_turn_model import SmartTurnModel
from jarvis.turns.turn_features import TurnFeatures
from jarvis.turns.turn_state_machine import PAUSED

SMART_TURN_AUDIO_S = 8.0
SAMPLE_RATE = 16_000


class PauseJudge:
    """The end-of-turn verdict on each tick of a pause.

    Silence is clocked from the VAD stop that opened the pause. On the pause's first tick the
    feature extractor reads the tokens and the utterance audio up to the VAD stop; Smart Turn
    scores the last 8 s of audio on that tick and every `smart_turn_every_ms` of ticks after, and
    the end-of-turn policy decides each tick. In `patient` mode the pause commits only at
    `patient_commit_ms`, as `late_commit`. The policy reads the thresholds of the pause's
    speaker. Each tick's features, token count, `p_audio` and verdict go to the pause recorder,
    which keeps one copy of the utterance's tokens. A hold verdict in `user_paused` keeps its
    reason and time.
    """

    def __init__(
        self,
        config: TurnsConfig,
        speech_in: SpeechInputPort | None,
        smart_turn: SmartTurnModel | None,
        features: FeatureExtractor,
        policy: EndOfTurnPolicy,
        recorder: PauseRecorder,
    ):
        self._config = config
        self._speech_in = speech_in
        self._smart_turn = smart_turn
        self._extractor = features
        self._policy = policy
        self._recorder = recorder
        self._onset: TurnFeatures | None = None
        self._p_audio: float | None = None
        self.p_end: float | None = None
        self.hold_reason: HoldReason | None = None
        self.held_since: float | None = None

    def view(self, state: TurnState) -> TurnView:
        """Returns `state` with the latest `p_end` while paused and the hold while thinking."""
        thinking = state == "user_thinking"
        return TurnView(
            state=state,
            p_end=self.p_end if state in PAUSED else None,
            hold_reason=self.hold_reason if thinking else None,
            held_since_ts=self.held_since if thinking else None,
        )

    def reset(self):
        """Clears the scores and the hold for a new pause."""
        self._onset = None
        self._p_audio = None
        self.p_end = None
        self.hold_reason = None
        self.held_since = None

    async def decide(
        self,
        now: float,
        state: TurnState,
        tokens: list[Token],
        utterance_start: float,
        speaker: str | None,
    ) -> EotVerdict:
        """Scores `speaker`'s pause at `now` and returns the verdict."""
        stop = self._recorder.started_ts
        silence_ms = (now - stop) * 1000
        if self._onset is None:
            audio = self._speech_in.recent_audio(SMART_TURN_AUDIO_S)
            spoken = audio[: max(len(audio) - round((now - stop) * SAMPLE_RATE), 0)]
            self._onset = await asyncio.to_thread(
                self._extractor.at_onset, tokens, spoken, utterance_start, stop
            )
        every = self._config.smart_turn_every_ms // self._config.tick_ms
        if self._smart_turn is not None and self._recorder.n_ticks % every == 0:
            audio = self._speech_in.recent_audio(SMART_TURN_AUDIO_S)
            self._p_audio = await asyncio.to_thread(self._smart_turn.probability, audio)
        verdict = self._policy.decide(self._onset, self._p_audio, silence_ms, state, speaker)
        if self._config.eot.mode == "patient":
            verdict = self._patient(verdict, silence_ms)
        self.p_end = verdict.p_end
        self._recorder.tick(
            {
                "ts": now,
                "state": state,
                "silence_ms": silence_ms,
                "p_audio": self._p_audio,
                "features": self._onset.model_dump(),
                "token_count": len(tokens),
                **verdict.model_dump(),
            },
            tokens,
        )
        if verdict.action == "hold" and state == "user_paused":
            self.hold_reason = verdict.hold_reason
            self.held_since = now
        return verdict

    def _patient(self, verdict: EotVerdict, silence_ms: float) -> EotVerdict:
        if silence_ms >= self._config.eot.patient_commit_ms:
            return verdict.model_copy(update={"action": "commit", "mode": "late_commit"})
        if verdict.action == "commit":
            action = "wait" if verdict.hold_reason is None else "hold"
            return verdict.model_copy(update={"action": action, "mode": None})
        return verdict
