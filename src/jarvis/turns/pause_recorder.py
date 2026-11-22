from typing import Any, Literal

from loguru import logger

from jarvis.contracts import EndOfTurnMode, PauseRecord, Token
from jarvis.ids import new_id
from jarvis.memory.pause_log import PauseLog
from jarvis.turns.conversation_clock import ConversationClock

RULE_VERSION = "start-1"


class PauseRecorder:
    """The record of each pause, from its onset to the pause log.

    A pause collects one entry per tick and one copy of the utterance's tokens. A resumed pause is
    written to the pause log when it closes. A committed pause waits for the answer's first audio
    or for `answered`, called when the answer begins without audio or the reply ends: the user
    resuming before either writes the pause as `committed_then_resumed` with the resume time as
    its end, and either writes it as `committed`. Each record carries `RULE_VERSION`.
    """

    def __init__(self, pauses: PauseLog, clock: ConversationClock):
        self._pauses = pauses
        self._clock = clock
        self._pause_id: str | None = None
        self._started_ts = 0.0
        self._ticks: list[dict[str, Any]] = []
        self._tokens: list[dict[str, Any]] = []
        self._committed: PauseRecord | None = None
        self._answered = False

    @property
    def started_ts(self) -> float:
        """The VAD stop that opened the current pause."""
        return self._started_ts

    @property
    def n_ticks(self) -> int:
        """The number of ticks recorded for the current pause."""
        return len(self._ticks)

    def open(self, started_ts: float):
        """Starts a new pause at the VAD stop `started_ts`."""
        self._pause_id = new_id("P")
        self._started_ts = started_ts
        self._ticks = []
        self._tokens = []
        self._answered = False

    def tick(self, entry: dict[str, Any], tokens: list[Token] | None = None):
        """Appends one tick's inputs and verdict and extends the utterance's token copy."""
        if tokens is not None and len(tokens) > len(self._tokens):
            self._tokens.extend(token.model_dump() for token in tokens[len(self._tokens) :])
        self._ticks.append(entry)

    async def close(
        self,
        now: float,
        verdict: Literal["commit", "resume"],
        mode: EndOfTurnMode | None,
        turn_id: str | None,
        outcome: Literal["committed", "user_resumed"],
    ):
        """Closes the current pause at `now`; a commit waits for the answer's first audio."""
        pause_id, self._pause_id = self._pause_id, None
        if self._ticks:
            self._ticks[0]["tokens"] = self._tokens
        record = PauseRecord(
            pause_id=pause_id,
            conversation_id=await self._clock.touch(now),
            turn_id=turn_id,
            started_ts=self._started_ts,
            ended_ts=now,
            verdict=verdict,
            end_of_turn_mode=mode,
            ticks=self._ticks,
            outcome=outcome,
            rule_version=RULE_VERSION,
        )
        if verdict == "commit":
            self._committed = record
        else:
            await self._pauses.append(record)

    def answered(self):
        """Records that the answer to the committed turn began without audio or ended."""
        self._answered = True

    async def watch(self, now: float, playing: bool):
        """Writes the committed pause once the answer has begun or plays.

        Logs the time from the VAD stop that opened the committed pause, the end of the owner's
        last words, to the first tick that finds the answer playing.
        """
        record = self._committed
        if record is None or not (self._answered or playing):
            return
        if playing:
            logger.info(
                "Reply audio {:.2f} s after the owner stopped speaking", now - record.started_ts
            )
        self._committed = None
        await self._pauses.append(record)

    async def resume(self, now: float, playing: bool) -> bool:
        """Writes the committed pause as resumed at `now` while its answer has not begun.

        The answer has begun once its audio is `playing` or `answered` was called. Returns whether
        the pause was written as resumed.
        """
        record = self._committed
        if record is None or self._answered or playing:
            return False
        self._committed = None
        update = {"outcome": "committed_then_resumed", "ended_ts": now}
        await self._pauses.append(record.model_copy(update=update))
        return True

    async def taken_back(self, now: float, playing: bool):
        """Writes the committed pause when the user takes the turn back at `now`.

        Before the answer has begun it is a resume; after, the commit stands and the pause is
        written as committed, the end of the user's turn.
        """
        if await self.resume(now, playing):
            return
        record = self._committed
        if record is None:
            return
        logger.info("Commit stands: a new turn {:.2f} s after it", now - record.ended_ts)
        self._committed = None
        await self._pauses.append(record)
