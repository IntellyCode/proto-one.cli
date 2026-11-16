from loguru import logger

from jarvis.config.turns_config import TurnsConfig
from jarvis.contracts import PartialTranscript, ResponderPort, Token
from jarvis.turns.commit_sequence import CommitSequence
from jarvis.turns.eot_verdict import EotVerdict
from jarvis.turns.pause_judge import PauseJudge
from jarvis.turns.pause_recorder import PauseRecorder
from jarvis.turns.speaker_runs import SpeakerRuns
from jarvis.turns.turn_state_machine import PAUSED, TurnStateMachine


def _verdict_line(verdict: EotVerdict, reason: str | None) -> str:
    """Returns the verdict's p_end, required silence, action and `reason` on one line."""
    p_end = "none" if verdict.p_end is None else f"{verdict.p_end:.2f}"
    return (
        f"p_end {p_end} required {verdict.required_ms:.0f}ms "
        f"action {verdict.action} reason {reason}"
    )


class UtteranceTracker:
    """The user's utterance, from its start to the end-of-turn verdict on its pause.

    The utterance keeps its start, its VAD stop and the latest partial with its raw tokens and its
    corrected text. Silence is clocked from the VAD stop alone: `silence_enter_ms` after it,
    `user_speaking` opens a pause in `user_paused`. Each decision asks the pause judge; a commit
    runs the commit sequence and a hold in `user_paused` enters `user_thinking`. A speech start in
    a paused state writes the pause as resumed.

    At the pause onset the responder starts its reply from the speaker runs of the partial, read
    by `SpeakerRuns`, together with the time the partial's audio reaches; a partial with changed
    words during the pause starts it again. A speech start in a paused state withdraws the reply.
    The speaker of the pause is the person of the partial's last run at the pause onset, and None
    without a partial.
    """

    def __init__(
        self,
        config: TurnsConfig,
        machine: TurnStateMachine,
        pause: PauseRecorder,
        judge: PauseJudge,
        commits: CommitSequence,
        responder: ResponderPort,
        runs: SpeakerRuns,
    ):
        self._silence_enter_ms = config.silence_enter_ms
        self._machine = machine
        self._pause = pause
        self._judge = judge
        self._commits = commits
        self._responder = responder
        self._runs = runs
        self._start_ts = 0.0
        self._vad_stop_ts: float | None = None
        self._partial: PartialTranscript | None = None
        self._tokens: list[Token] = []
        self._text = ""
        self._drafted = ""
        self._verdict: EotVerdict | None = None
        self._speaker: str | None = None

    def begin(self, start_ts: float):
        """Starts a new utterance at `start_ts`."""
        self._start_ts = start_ts
        self._vad_stop_ts = None
        self._partial = None
        self._tokens = []
        self._text = ""
        self._drafted = ""

    async def speech_started(self, onset_ts: float, now: float):
        """Enters `user_speaking` on a speech start at `onset_ts` outside the speaking states.

        From `idle` a new utterance begins; from a paused state the draft is discarded, the pause
        closes as resumed and the utterance goes on.
        """
        state = self._machine.state
        if state in PAUSED:
            self._responder.withdraw()
            self._drafted = ""
            if self._verdict is not None:
                logger.info("Pause resume: {}", _verdict_line(self._verdict, "user_resumed"))
            await self._pause.close(now, "resume", None, None, "user_resumed")
        elif state == "idle":
            self.begin(onset_ts)
        self._vad_stop_ts = None
        self._machine.enter("user_speaking", now)

    def stopped(self, offset_ts: float):
        """Records the VAD stop at `offset_ts` while the user is speaking."""
        if self._machine.state == "user_speaking":
            self._vad_stop_ts = offset_ts

    def heard(self, partial: PartialTranscript):
        """Keeps the latest partial, its raw tokens and its corrected text.

        In a paused state, changed words draft the first line again.
        """
        self._partial = partial
        self._tokens = partial.tokens
        self._text = partial.text
        if self._machine.state in PAUSED:
            self._draft()

    def open_pause(self, now: float):
        """Opens a pause and drafts the first line once `silence_enter_ms` follows the VAD stop."""
        stop = self._vad_stop_ts
        if self._machine.state == "user_speaking" and stop is not None:
            if (now - stop) * 1000 >= self._silence_enter_ms:
                self._pause.open(stop)
                self._judge.reset()
                self._verdict = None
                partial = self._partial
                runs = None if partial is None else self._runs.partial(partial).runs
                self._speaker = None if runs is None else runs[-1].person_id
                self._machine.enter("user_paused", now)
                self._draft()

    async def decide(self, now: float):
        """Acts on the pause judge's verdict at `now`."""
        state = self._machine.state
        verdict = await self._judge.decide(
            now, state, self._tokens, self._start_ts, self._speaker
        )
        self._verdict = verdict
        if verdict.action == "commit":
            logger.info("Pause commit: {}", _verdict_line(verdict, verdict.mode))
            await self._commits.commit(verdict.mode, now, self._vad_stop_ts, self._partial)
        elif verdict.action == "hold" and state == "user_paused":
            self._machine.enter("user_thinking", now)

    def _draft(self):
        if self._text and self._text != self._drafted:
            self._responder.anticipate(
                self._runs.partial(self._partial), self._partial.audio_end_ts
            )
            self._drafted = self._text
