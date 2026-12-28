from collections.abc import Callable
from typing import Literal

from loguru import logger

from jarvis.contracts.literals import SPEAKING_STATES as SPEAKING
from jarvis.turns.reply_runner import ReplyRunner
from jarvis.turns.turn_state_machine import TurnStateMachine
from jarvis.turns.utterance_tracker import UtteranceTracker


class Interruption:
    """The user taking the turn back from Jarvis.

    A speech start while the committed turn is `unanswered` and its audio not yet `playing`, in
    any state, is a resume: it stops the reply, starts a new utterance at the onset and enters
    `user_speaking`. A voice barge-in in a speaking state stops the reply, starts a new utterance
    and enters `user_speaking`; a key barge-in stops the reply and enters `idle`. Stopping
    silences the reply and rewinds System 1's session to what happened, at the moment the owner's
    words arrive.
    """

    def __init__(
        self,
        machine: TurnStateMachine,
        utterance: UtteranceTracker,
        runner: ReplyRunner,
        playing: Callable[[], bool],
    ):
        self._playing = playing
        self._machine = machine
        self._utterance = utterance
        self._runner = runner

    async def resume(self, onset_ts: float, now: float) -> bool:
        """Resumes the committed turn on a speech start at `onset_ts`; returns whether it did."""
        if not self._machine.unanswered or self._playing():
            return False
        self._machine.unanswered = False
        logger.debug("Resumed before the answer began: state={}", self._machine.state)
        await self._runner.stop()
        self._utterance.begin(onset_ts)
        self._machine.enter("user_speaking", now)
        return True

    async def barge_in(
        self, source: Literal["key", "voice"], now: float, onset_ts: float | None = None
    ):
        """Stops the speech in progress; does nothing outside the speaking states.

        A voice barge-in starts the new utterance at `onset_ts`, or at `now` when it is None.
        """
        if self._machine.state not in SPEAKING:
            return
        logger.debug("Barge-in: source={} state={} at={:.2f}", source, self._machine.state, now)
        if source == "voice":
            self._machine.unanswered = False
            self._utterance.begin(now if onset_ts is None else onset_ts)
        await self._runner.stop()
        self._machine.enter("user_speaking" if source == "voice" else "idle", now)
