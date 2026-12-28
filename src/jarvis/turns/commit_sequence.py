import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable

from loguru import logger

from jarvis.contracts import (
    AnswerUnit,
    Channel,
    EndOfTurnMode,
    FinalTranscript,
    Line,
    ResponderPort,
    SpeechInputPort,
    SpeechOutputPort,
    SpokenClause,
    SpokenResult,
    TurnRecord,
    TypedMode,
)
from jarvis.ids import new_id
from jarvis.signals.reply_reader import NOTHING
from jarvis.turns.final_words import line_of
from jarvis.turns.queued_speech import QueuedItem, QueuedSpeech
from jarvis.turns.reply_runner import ReplyRunner
from jarvis.turns.spoken_reply import SpokenReply
from jarvis.turns.turn_recorder import TurnRecorder
from jarvis.turns.turn_state_machine import TurnStateMachine


class CommitSequence:
    """The reply to a committed user turn, run as the current reply.

    `commit` answers a spoken turn and `text` a typed line, both writing the turns and returning
    the controller to `idle` when the reply ends. A typed line first writes the speech `held`
    during earlier replies, one user turn per item, and answers them all in one query. `queued`
    answers the held speech alone and `write_held` writes it with no reply. A `<|nothing|>`
    answer records no assistant turn and marks the answered turns off the record.
    `unsure_confidence` is the word confidence below which System 1 is told a word is unsure.
    """

    def __init__(
        self,
        machine: TurnStateMachine,
        runner: ReplyRunner,
        recorder: TurnRecorder,
        speech_in: SpeechInputPort | None,
        unsure_confidence: float,
        speech_out: SpeechOutputPort,
        typed: TypedMode,
        responder: ResponderPort,
        held: QueuedSpeech,
        now: Callable[[], float],
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ):
        self._held = held
        self._machine = machine
        self._runner = runner
        self._recorder = recorder
        self._speech_in = speech_in
        self._unsure = unsure_confidence
        self._speech_out = speech_out
        self._typed = typed
        self._responder = responder
        self._now = now
        self._sleep = sleep

    async def commit(
        self,
        mode: EndOfTurnMode,
        now: float,
        speech_end_ts: float | None,
        final: FinalTranscript,
    ):
        """Commits the paused user turn at `now` as `mode`, on the transcript `final`.

        `speech_end_ts` is the VAD stop time of the speech the turn covers.
        """
        turn_id = new_id("T")
        logger.debug(
            "Commit: turn={} utt={} mode={} at={:.2f} speech_end={}",
            turn_id,
            final.utterance_id,
            mode,
            now,
            speech_end_ts,
        )
        self._machine.enter("answer_speaking", now)
        self._machine.unanswered = True
        self._runner.start(
            self.voice(turn_id, mode, final, commit_ts=now, speech_end_ts=speech_end_ts)
        )
        try:
            await self._recorder.conversation(now)
        except Exception:
            logger.exception("Opening the conversation of {} failed", turn_id)

    async def voice(
        self,
        turn_id: str,
        mode: EndOfTurnMode,
        final: FinalTranscript,
        commit_ts: float,
        speech_end_ts: float | None = None,
    ):
        """Replies to the spoken turn `turn_id` on `final`, committed at `commit_ts` as `mode`."""
        self._typed.on = False
        me = asyncio.current_task()
        reply = self._reply()
        try:
            self._speech_in.close(final)
            started: asyncio.Future[TurnRecord | None] = asyncio.get_running_loop().create_future()
            written = asyncio.create_task(self._written(turn_id, mode, final, commit_ts, started))
            lines = [line_of(final, self._unsure)]
            reply.start(self._mind(me, started, lines, speech_end_ts))
            results = await self._answer(me, turn_id, reply)
            turn = await written
            if turn is None:
                return
            last_word_end = final.words[-1].end_ts if final.words else final.t_end
            await self._record(reply, results, commit_ts, last_word_end, turn.person_id, [turn])
        except Exception:
            logger.exception("Voice reply to {} failed", turn_id)
        finally:
            await reply.close()
            self._machine.unanswered = False
            self._runner.finish(me)

    async def text(self, text: str, now: float):
        """Replies to `text`, typed at `now`."""
        self._typed.on = True
        me = asyncio.current_task()
        reply = self._reply()
        try:
            _, lines = await self._write_held(self._held.take(), now)
            user_turn = await self._recorder.text_user(text, now)
            lines.append(Line(text=text, typed=True))
            await self._turn_reply(me, reply, user_turn, lines, now)
        except Exception:
            logger.exception("Text reply failed")
        finally:
            await reply.close()
            self._runner.finish(me)

    async def queued(self, now: float):
        """Replies at `now` to the held speech, one user turn per held item, in one query."""
        me = asyncio.current_task()
        reply = self._reply()
        try:
            turns, lines = await self._write_held(self._held.take(), now)
            turn = turns[-1]
            self._typed.on = turn.channel == "text"
            logger.debug(
                "Held turns answered in one query: count={} turn={}", len(turns), turn.turn_id
            )
            await self._turn_reply(me, reply, turn, lines, now)
        except Exception:
            logger.exception("Queued reply failed")
        finally:
            await reply.close()
            self._runner.finish(me)

    async def _turn_reply(
        self,
        me: asyncio.Task[None] | None,
        reply: SpokenReply,
        turn: TurnRecord,
        lines: list[Line],
        now: float,
    ) -> TurnRecord | None:
        """Answers `lines`, the words of the written `turn`, and records the reply."""
        reply.start(self._mind(me, _prepared(turn), lines))
        results = await self._answer(me, turn.turn_id, reply)
        return await self._record(
            reply,
            results,
            now,
            None,
            turn.person_id,
            [turn],
            channel="text" if turn.channel == "text" else None,
        )

    async def _write_held(
        self, items: list[QueuedItem], now: float
    ) -> tuple[list[TurnRecord], list[Line]]:
        """Writes one user turn per held item and returns the turns and their speech lines.

        A write that raises returns `items` to the hold.
        """
        turns: list[TurnRecord] = []
        lines: list[Line] = []
        try:
            for item in items:
                if isinstance(item, str):
                    turns.append(await self._recorder.text_user(item, now))
                    lines.append(Line(text=item, typed=True))
                else:
                    turns.append(await self._recorder.voice_user(new_id("T"), None, item))
                    lines.append(line_of(item, self._unsure))
        except Exception:
            self._held.put_back(items)
            raise
        return turns, lines

    async def write_held(self, now: float):
        """Writes every held item as its user turn at `now`, with no reply."""
        turns, _ = await self._write_held(self._held.take(), now)
        if turns:
            logger.debug("Held turns written without reply: count={}", len(turns))

    def _reply(self) -> SpokenReply:
        return SpokenReply(self._speech_out, self._responder.voice)

    async def _written(
        self,
        turn_id: str,
        mode: EndOfTurnMode,
        final: FinalTranscript,
        commit_ts: float,
        started: asyncio.Future[TurnRecord | None],
    ) -> TurnRecord | None:
        """Returns the user turn of `final` once written, or None when nothing was heard.

        `started` resolves ahead of the write to the turn the mind answers, or to None.
        """
        try:
            if not final.text.strip():
                logger.debug("Nothing heard: turn={} utt={}", turn_id, final.utterance_id)
                return None
            logger.debug("Final transcript of {} at {:.2f} s", turn_id, self._now() - commit_ts)
            started.set_result(await self._recorder.voice_preview(turn_id, mode, final))
            return await self._recorder.voice_user(turn_id, mode, final)
        finally:
            if not started.done():
                started.set_result(None)

    async def _mind(
        self,
        me: asyncio.Task[None] | None,
        started: Awaitable[TurnRecord | None],
        lines: list[Line],
        speech_end_ts: float | None = None,
    ) -> AsyncIterator[AnswerUnit]:
        """Yields the mind's answer sentences for the turn `started` resolves to."""
        turn = await started
        if turn is None or not self._runner.is_current(me):
            return
        async for unit in self._responder.mind(turn, lines, speech_end_ts):
            yield unit

    async def _answer(
        self, me: asyncio.Task[None] | None, turn_id: str, reply: SpokenReply
    ) -> list[SpokenResult]:
        try:
            await reply.speak()
        except Exception:
            logger.exception("Voice reply to {} failed", turn_id)
            reply.failed = True
        self._responder.lines_played(reply.played_ids)
        if self._runner.is_current(me):
            if reply.paused is not None and not reply.said:
                logger.debug("Voice reply paused by usage: turn={}", turn_id)
                await self._speech_out.say(_one(reply.paused), new_id("U"))
            elif reply.connection:
                fallback = await self._speech_out.say(
                    _one(self._responder.connection_line()), new_id("U")
                )
                reply.results.append(fallback)
        return reply.results

    async def _record(
        self,
        reply: SpokenReply,
        results: list[SpokenResult],
        started_ts: float,
        last_word_end: float | None,
        addressee_id: str | None,
        answered: list[TurnRecord],
        channel: Channel | None = None,
    ) -> TurnRecord | None:
        if NOTHING in reply.text and not reply.text.replace(NOTHING, "").strip():
            await self._recorder.withhold(answered)
        spoken = any(result.text_spoken for result in results)
        humour_types = reply.humour_types if spoken else []
        return await self._recorder.reply(
            results if spoken else [],
            started_ts,
            last_word_end,
            end_of_turn_mode=None,
            failed=reply.failed,
            source="system1",
            opener=reply.opener,
            bridge_source="none",
            bridge_text=None,
            task_id=None,
            injected_ids=[],
            humour_types=humour_types,
            humour_clause_indices=reply.humour_clauses[: len(humour_types)],
            raw_text=reply.text or None,
            addressee_id=addressee_id,
            channel=channel,
        )


async def _prepared(turn: TurnRecord) -> TurnRecord:
    return turn


async def _one(text: str) -> AsyncIterator[SpokenClause]:
    yield SpokenClause(text=text)
