"""One reply of Jarvis's, whatever it answers."""

import asyncio
from collections.abc import AsyncIterator, Callable, Sequence
from typing import TYPE_CHECKING

from loguru import logger

from jarvis.contracts import (
    AnswerUnit,
    Line,
    ResponderPort,
    SpeechOutputPort,
    SpokenClause,
    SpokenResult,
    TurnRecord,
    TurnSource,
    TypedMode,
)
from jarvis.ids import new_id
from jarvis.sdk.sdk_session import ConnectionTroubleError
from jarvis.sdk.usage_paused_error import UsagePausedError
from jarvis.signals.reply_reader import NOTHING, ReplyReader
from jarvis.speech.joined_text import joined_text
from jarvis.turns.notices import Notices
from jarvis.turns.turn_recorder import TurnRecorder

if TYPE_CHECKING:
    from jarvis.brain.generation import Generation


class ReplyTask:
    """One reply, from the call of System 1 to its record.

    Construction asks the responder, so from then on the owner's words belong to a reply that
    `stop` can end. `run` speaks the sentences as they come, says the usage or connection line of
    a failed query and writes the turns. `reply_id` names the reply on each clause, each tool
    event and the assistant turn.

    Args:
        speech_out: Speaks the reply.
        responder: System 1.
        recorder: Writes the turns.
        notices: Put off when a turn about them fails.
        typed: Set to the channel the reply answers: text when every turn is typed.
        now: The clock, in seconds.
        done: Called with the reply when `run` ends.
        conversation_id: The conversation the reply belongs to.
        turns: The owner's turns it answers, unwritten, oldest first; none for the turn Jarvis
            starts about the waiting notices.
        lines: His words as System 1 reads them, one for each of `turns`.
        draft: The draft of his utterance, which this reply commits.
        last_word_end: When his last spoken word ended, from which the latency is measured.
        source: The `source` of the assistant turn.
        resumable: Whether speech of his before the first sound takes the committed turn back.
    """

    def __init__(
        self,
        speech_out: SpeechOutputPort,
        responder: ResponderPort,
        recorder: TurnRecorder,
        notices: Notices,
        typed: TypedMode,
        now: Callable[[], float],
        done: Callable[["ReplyTask"], None],
        conversation_id: str,
        turns: Sequence[TurnRecord] = (),
        lines: Sequence[Line] = (),
        draft: "Generation | None" = None,
        last_word_end: float | None = None,
        source: TurnSource = "system1",
        resumable: bool = False,
    ):
        self.reply_id = new_id("U")
        self._speech_out = speech_out
        self._responder = responder
        self._recorder = recorder
        self._notices = notices
        self._typed = typed
        self._now = now
        self._done = done
        self._turns = list(turns)
        self._last_word_end = last_word_end
        self._source = source
        self._resumable = resumable
        self._started_ts = now()
        self._sounded = False
        self._dropped = False
        self._stopped = False
        self._failed = False
        self._trouble: Exception | None = None
        self._reader = ReplyReader()
        self._texts: list[str] = []
        self._openers: list[str] = []
        self._quiet = responder.failing
        spoken = [turn for turn in self._turns if turn.channel == "voice"]
        self._answered = (spoken or self._turns or [None])[-1]
        if self._answered is not None:
            typed.on = self._answered.channel == "text"
        self._units = responder.answer(
            conversation_id, self.reply_id, self._answered, list(lines) or None, draft
        )

    @property
    def sounded(self) -> bool:
        """Whether the reply has played its first audio."""
        return self._sounded or self._speech_out.audio_started()

    @property
    def unanswered(self) -> bool:
        """Whether his speech now takes the committed turn back."""
        return self._resumable and not self.sounded

    def observe(self):
        """Keeps what `sounded` reads now, past the end of the utterance that played."""
        self._sounded = self.sounded

    async def run(self):
        """Speaks the reply to its end and writes its turns."""
        writing = asyncio.create_task(self._write_turns())
        try:
            results = await self._speak()
            if results is None:
                return
            if not self._stopped:
                await self._responder.ended([i for r in results for i in r.played_ids])
            if not self._dropped:
                await self._say_failure(results)
            await writing
            await self._record(results)
            failing = self._responder.failing
            if not self._turns and not self._dropped and (self._failed or failing):
                self._notices.postpone(self._now(), failing)
        except Exception:
            logger.exception("Reply {} failed", self.reply_id)
            if not self._turns:
                self._notices.postpone(self._now())
        finally:
            await writing
            self._done(self)

    async def stop(self):
        """Silences the reply and has System 1 stop at the cut.

        A reply whose audio has all played is left to end.
        """
        self._dropped = True
        sounded = self._speech_out.audio_started()
        cut = self._speech_out.stop()
        if cut is None and sounded:
            return
        self._stopped = True
        try:
            await self._responder.stop(cut)
        except Exception as error:
            logger.warning("Responder stop failed: {}", error)

    async def _speak(self) -> list[SpokenResult] | None:
        """Speaks the sentences; returns None when a turn about the notices could not sound."""
        try:
            return [await self._speech_out.say(self._clauses(), self.reply_id)]
        except Exception:
            logger.exception("Speaking reply {} failed", self.reply_id)
            self._failed = True
            if self._turns:
                return []
            if not self._stopped:
                await self._responder.stop()
            self._notices.postpone(self._now())
            return None

    async def _clauses(self) -> AsyncIterator[SpokenClause]:
        """Yields a clause for each sentence with words, and notes how the query failed."""
        try:
            async for unit in self._units:
                clause = self._clause(unit)
                if clause is not None:
                    yield clause
        except (UsagePausedError, ConnectionTroubleError) as error:
            logger.warning("Reply without its query (role responder): {}", error)
            self._trouble = error
        except Exception:
            logger.exception("Reply failed")
            self._failed = True

    def _clause(self, unit: AnswerUnit) -> SpokenClause | None:
        self._texts.append(unit.text)
        text = self._reader.read(unit.text)
        if not text:
            logger.debug("Sentence silent: chars={}", len(unit.text))
            return None
        logger.debug("Sentence spoken: chars={}", len(text))
        written = self._reader.strip(unit.text)
        if unit.opener:
            self._openers.append(written)
        return SpokenClause(
            text=text, written=written, speech_id=unit.speech_id, opener=unit.opener
        )

    async def _say_failure(self, results: list[SpokenResult]):
        """Says the usage or connection line of a failed query and adds it to `results`.

        A turn about the notices says it when no sentence came and the query before succeeded;
        the usage line answers him only when nothing else was said.
        """
        if self._trouble is None:
            return
        if not self._turns and (self._quiet or self._texts):
            return
        paused = isinstance(self._trouble, UsagePausedError)
        if paused and any(result.text_spoken for result in results):
            return
        line = str(self._trouble) if paused else self._responder.connection_line()
        if not self._turns:
            self._texts.append(line)
        results.append(await self._speech_out.say(_one(line), self.reply_id))

    async def _write_turns(self):
        for turn in self._turns:
            try:
                await self._recorder.write(turn)
            except Exception:
                logger.exception("Writing turn {} failed", turn.turn_id)

    async def _record(self, results: list[SpokenResult]):
        text = "".join(self._texts)
        spoken = any(result.text_spoken for result in results)
        if not self._turns:
            if spoken and not self._failed:
                await self._recorder.reply(
                    results,
                    self._started_ts,
                    None,
                    end_of_turn_mode="proactive",
                    source=self._source,
                    bridge_source=None,
                    raw_text=text or None,
                    channel="text" if self._typed.on else None,
                    utterance_id=self.reply_id,
                )
            return
        answered = self._answered
        if NOTHING in text and not text.replace(NOTHING, "").strip():
            await self._recorder.withhold([answered])
        await self._recorder.reply(
            results if spoken else [],
            self._started_ts,
            self._last_word_end,
            end_of_turn_mode=None,
            failed=self._failed or self._trouble is not None,
            source=self._source,
            opener=joined_text(self._openers),
            bridge_source="none",
            raw_text=text or None,
            addressee_id=answered.person_id,
            channel="text" if answered.channel == "text" else None,
            utterance_id=self.reply_id,
        )


async def _one(text: str) -> AsyncIterator[SpokenClause]:
    yield SpokenClause(text=text)
