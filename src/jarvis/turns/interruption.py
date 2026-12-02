from collections.abc import Callable
from typing import Literal

from loguru import logger

from jarvis.turns.pause_recorder import PauseRecorder
from jarvis.turns.reply_runner import ReplyRunner
from jarvis.turns.turn_state_machine import SPEAKING, TurnStateMachine
from jarvis.turns.utterance_tracker import UtteranceTracker


class Interruption:
    """The user taking the turn back from Jarvis.

    A speech start after a commit and before the answer has begun, its audio not yet `playing`, in
    any state, is a resume:
    it writes the pause as `committed_then_resumed`, yields the floor, starts a new utterance at
    the onset and enters `user_speaking`. A voice barge-in in a speaking state yields the floor
    and enters `user_speaking`, first writing the committed pause as taken back and starting a
    new utterance; a key barge-in cuts the reply and enters `idle`. Yielding the floor silences
    the reply and leaves System 1's generation running.
    """

    def __init__(
        self,
        machine: TurnStateMachine,
        pause: PauseRecorder,
        utterance: UtteranceTracker,
        runner: ReplyRunner,
        playing: Callable[[], bool],
    ):
        self._playing = playing
        self._machine = machine
        self._pause = pause
        self._utterance = utterance
        self._runner = runner

    async def resume(self, onset_ts: float, now: float) -> bool:
        """Resumes the committed turn on a speech start at `onset_ts`; returns whether it did."""
        if not await self._pause.resume(now, self._playing()):
            return False
        logger.debug("Resumed before the answer began: state={}", self._machine.state)
        await self._runner.yield_floor()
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
            await self._pause.taken_back(now, self._playing())
            self._utterance.begin(now if onset_ts is None else onset_ts)
            await self._runner.yield_floor()
        else:
            await self._runner.cut()
        self._machine.enter("user_speaking" if source == "voice" else "idle", now)
