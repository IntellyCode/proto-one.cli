from jarvis.config.turns_config import TurnsConfig
from jarvis.contracts import Token
from jarvis.turns.commit_sequence import CommitSequence
from jarvis.turns.pause_judge import PauseJudge
from jarvis.turns.pause_recorder import PauseRecorder
from jarvis.turns.turn_state_machine import PAUSED, TurnStateMachine


class UtteranceTracker:
    """The user's utterance, from its start to the end-of-turn verdict on its pause.

    The utterance keeps its start, its VAD stop, the latest partial's raw tokens and its corrected
    text. Silence is clocked from the VAD stop alone: `silence_enter_ms` after it, `user_speaking`
    opens a pause in `user_paused`. Each decision asks the pause judge; a commit runs the commit
    sequence with the corrected text of the latest partial and a hold in `user_paused` enters
    `user_thinking`. A speech start in a paused state writes the pause as resumed.
    """

    def __init__(
        self,
        config: TurnsConfig,
        machine: TurnStateMachine,
        pause: PauseRecorder,
        judge: PauseJudge,
        commits: CommitSequence,
    ):
        self._silence_enter_ms = config.silence_enter_ms
        self._machine = machine
        self._pause = pause
        self._judge = judge
        self._commits = commits
        self._start_ts = 0.0
        self._vad_stop_ts: float | None = None
        self._tokens: list[Token] = []
        self._text = ""

    def begin(self, start_ts: float):
        """Starts a new utterance at `start_ts`."""
        self._start_ts = start_ts
        self._vad_stop_ts = None
        self._tokens = []
        self._text = ""

    async def speech_started(self, onset_ts: float, now: float):
        """Enters `user_speaking` on a speech start at `onset_ts` outside the speaking states.

        From `idle` a new utterance begins; from a paused state the pause closes as resumed and
        the utterance goes on.
        """
        state = self._machine.state
        if state in PAUSED:
            await self._pause.close(now, "resume", None, None, "user_resumed")
        elif state == "idle":
            self.begin(onset_ts)
        self._vad_stop_ts = None
        self._machine.enter("user_speaking", now)

    def stopped(self, offset_ts: float):
        """Records the VAD stop at `offset_ts` while the user is speaking."""
        if self._machine.state == "user_speaking":
            self._vad_stop_ts = offset_ts

    def heard(self, tokens: list[Token], text: str):
        """Keeps the raw tokens and the corrected text of the latest partial."""
        self._tokens = tokens
        self._text = text

    def open_pause(self, now: float):
        """Opens a pause once `silence_enter_ms` has passed since the VAD stop."""
        stop = self._vad_stop_ts
        if self._machine.state == "user_speaking" and stop is not None:
            if (now - stop) * 1000 >= self._silence_enter_ms:
                self._pause.open(stop)
                self._judge.reset()
                self._machine.enter("user_paused", now)

    async def decide(self, now: float):
        """Acts on the pause judge's verdict at `now`."""
        state = self._machine.state
        verdict = await self._judge.decide(now, state, self._tokens, self._start_ts)
        if verdict.action == "commit":
            await self._commits.commit(verdict.mode, now, self._text)
        elif verdict.action == "hold" and state == "user_paused":
            self._machine.enter("user_thinking", now)
