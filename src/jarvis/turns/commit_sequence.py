import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable

from loguru import logger

from jarvis.contracts import (
    AnswerUnit,
    Channel,
    EndOfTurnMode,
    FinalTranscript,
    PartialTranscript,
    ResponderPort,
    SpeechInputPort,
    SpeechOutputPort,
    SpokenClause,
    SpokenResult,
    ThoughtFate,
    TurnRecord,
    TypedMode,
)
from jarvis.ids import new_id
from jarvis.turns.pause_recorder import PauseRecorder
from jarvis.turns.reply_runner import ReplyRunner
from jarvis.turns.speaker_runs import SpeakerRuns
from jarvis.turns.spoken_reply import SpokenReply
from jarvis.turns.turn_recorder import TurnRecorder
from jarvis.turns.turn_state_machine import TurnStateMachine


class CommitSequence:
    """The reply to a committed user turn, run as the current reply.

    A voice commit enters `answer_speaking`, starts the reply and closes the pause as committed.
    The reply starts the responder's
    `mind` at commit while the final transcript pass runs; the responder adopts the reply it
    began at the pause when its transcript reaches the end of the committed speech within
    `responder.early_tolerance_ms`. `SpeakerRuns` splits the final
    transcript into the runs of each speaker and one user turn per run is written; the mind
    answers the last. The voice speaks the answer sentences as the mind wrote them, on the
    answer lane while the reply is current. The first answer sentence, or the reply's end, tells
    the pause recorder that the answer has begun.

    A steer, routed by the reply runner, drops the sentences that wait, lets the playing sentence
    finish and speaks the steered answer as the next utterance of the same reply. The assistant
    turn holds the words of every utterance, with the mind's sentences in `raw_text`, and
    addresses the person of the user turn it answers; it carries `end_of_turn_mode="repair"`
    when a steered answer spoke. Each thought a steer delivered reaches `resolved` after the
    record attempt in every outcome: `voiced` with the written turn's id when its segment spoke,
    `declined` when its segment ended with `<|nothing|>`, and `None` when a stop closed the reply
    before its segment spoke. A turn whose answer is `<|nothing|>` speaks nothing and writes
    no assistant turn. A reply cut by a barge-in before any word played writes an interrupted
    assistant turn with empty text. A reply that raises is logged at ERROR and recorded as
    interrupted with what was spoken. A mind error leaves the turn silent when nothing played.
    A reply a usage limit refuses or cuts before any answer speaks the gate's
    line. A mind that loses its
    connection speaks the responder's connection line through speech output and records the
    assistant turn as failed. Every reply ends by returning the controller to `idle`. A typed
    turn writes the owner's user turn and runs the same reply on one run of the owner marked
    typed; it sets `typed.on`, and the next spoken turn clears it. A reply written as text
    records its assistant turn on the text channel. Time comes from `now` and waits from
    `sleep`.
    """

    def __init__(
        self,
        machine: TurnStateMachine,
        runner: ReplyRunner,
        recorder: TurnRecorder,
        pause: PauseRecorder,
        speech_in: SpeechInputPort | None,
        runs: SpeakerRuns,
        speech_out: SpeechOutputPort,
        typed: TypedMode,
        responder: ResponderPort,
        resolved: Callable[[str, ThoughtFate | None, str | None], None],
        now: Callable[[], float],
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ):
        self._machine = machine
        self._runner = runner
        self._recorder = recorder
        self._pause = pause
        self._speech_in = speech_in
        self._runs = runs
        self._speech_out = speech_out
        self._typed = typed
        self._responder = responder
        self._resolved = resolved
        self._now = now
        self._sleep = sleep

    async def commit(
        self,
        mode: EndOfTurnMode,
        now: float,
        speech_end_ts: float | None = None,
        partial: PartialTranscript | None = None,
    ):
        """Commits the paused user turn at `now` as `mode`.

        `speech_end_ts` is the VAD stop time of the speech the turn covers. `partial` is the
        last partial transcript heard; its words stand in when the final pass returns none.
        """
        turn_id = new_id("T")
        logger.info("Committed turn {} ({})", turn_id, mode)
        self._machine.enter("answer_speaking", now)
        self._runner.start(
            self.voice(
                turn_id,
                mode,
                commit_ts=now,
                speech_end_ts=speech_end_ts,
                partial=partial,
            )
        )
        try:
            await self._pause.close(now, "commit", mode, turn_id, "committed")
        except Exception:
            logger.exception("Closing the pause of {} failed", turn_id)

    async def voice(
        self,
        turn_id: str,
        mode: EndOfTurnMode,
        commit_ts: float,
        speech_end_ts: float | None = None,
        partial: PartialTranscript | None = None,
    ):
        """Replies to the spoken turn `turn_id`, committed at `commit_ts` as `mode`."""
        self._typed.on = False
        me = asyncio.current_task()
        reply = self._reply(me)
        record: TurnRecord | None = None
        try:
            finals: list[FinalTranscript] = []
            turns: list[TurnRecord] = []
            broken: list[BaseException] = []
            flush = asyncio.create_task(self._speech_in.flush())
            written = asyncio.create_task(
                self._written(
                    turn_id, mode, flush, commit_ts, finals, turns, broken, partial
                )
            )
            reply.start(self._mind(me, written, speech_end_ts))
            results = await self._answer(me, turn_id, reply)
            await written
            if broken:
                raise broken[0]
            if not finals:
                return
            final = finals[0]
            last_word_end = final.words[-1].end_ts if final.words else final.t_end
            record = await self._record(
                reply,
                results,
                commit_ts,
                last_word_end,
                turns[-1].person_id,
                self._runner.barged_in(me),
            )
        except Exception:
            logger.exception("Voice reply to {} failed", turn_id)
        finally:
            await reply.close()
            reply.resolve(self._resolved, None if record is None else record.turn_id)
            self._pause.answered()
            self._runner.finish(me)

    async def text(self, text: str, now: float):
        """Replies to `text`, typed at `now`."""
        self._typed.on = True
        me = asyncio.current_task()
        reply = self._reply(me)
        record: TurnRecord | None = None
        try:
            user_turn = await self._recorder.text_user(text, now)
            reply.start(self._mind(me, _prepared(user_turn)))
            results = await self._answer(me, user_turn.turn_id, reply)
            record = await self._record(
                reply,
                results,
                now,
                None,
                user_turn.person_id,
                self._runner.barged_in(me),
                channel="text",
            )
        except Exception:
            logger.exception("Text reply failed")
        finally:
            await reply.close()
            reply.resolve(self._resolved, None if record is None else record.turn_id)
            self._runner.finish(me)

    def _reply(self, me: asyncio.Task[None] | None) -> SpokenReply:
        reply = SpokenReply(
            self._speech_out,
            self._responder.voice,
            self._pause.answered,
            self._responder.heard,
            self._sleep,
        )
        self._runner.attach(me, reply)
        return reply

    async def _written(
        self,
        turn_id: str,
        mode: EndOfTurnMode,
        flush: asyncio.Task[FinalTranscript],
        commit_ts: float,
        finals: list[FinalTranscript],
        turns: list[TurnRecord],
        broken: list[BaseException],
        partial: PartialTranscript | None = None,
    ) -> TurnRecord | None:
        """Returns the last user turn once the flush and its runs' writes complete.

        The final pass supplies the words; when it returns none and the last partial holds
        words, the partial's transcript stands in for it. A turn with no words from either
        source records no user turn.

        Returns:
            The turn the mind answers, or None when nothing was heard or on failure.
        """
        try:
            final = await flush
            if final is None or not final.text.strip():
                if partial is not None and partial.text.strip():
                    logger.warning(
                        "Final transcript empty; committing the last partial ({} words)",
                        len(partial.words),
                    )
                    final = _from_partial(partial)
            if final is None or not final.text.strip():
                logger.info("Nothing heard; no turn committed")
                return None
            finals.append(final)
            logger.debug("Final transcript of {} at {:.2f} s", turn_id, self._now() - commit_ts)
            heard = self._runs.heard(final)
            user_turns = await self._recorder.voice_user(turn_id, mode, final, heard)
        except Exception as error:
            broken.append(error)
            return None
        turns.extend(user_turns)
        return user_turns[-1]

    async def _mind(
        self,
        me: asyncio.Task[None] | None,
        prepared: Awaitable[TurnRecord | None],
        speech_end_ts: float | None = None,
    ) -> AsyncIterator[AnswerUnit]:
        """Yields the mind's answer sentences for the turn `prepared` resolves to."""
        turn = await prepared
        if turn is None or not self._runner.is_current(me):
            return
        async for unit in self._responder.mind(turn, speech_end_ts):
            yield unit

    async def _answer(
        self, me: asyncio.Task[None] | None, turn_id: str, reply: SpokenReply
    ) -> list[SpokenResult]:
        try:
            await reply.speak()
        except Exception:
            logger.exception("Voice reply to {} failed", turn_id)
            reply.failed = True
        if self._runner.is_current(me):
            if reply.paused is not None and not reply.said:
                logger.info("Voice reply to {} paused by usage", turn_id)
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
        barged_in: bool,
        channel: Channel | None = None,
    ) -> TurnRecord | None:
        spoken = any(result.text_spoken for result in results)
        injected_ids: list[str] = []
        humour_types = []
        if spoken:
            injected_ids = self._responder.last_injected_ids
            humour_types = reply.humour_types
        return await self._recorder.reply(
            results if spoken else [],
            started_ts,
            last_word_end,
            end_of_turn_mode="repair" if reply.repaired else None,
            filler=None,
            failed=reply.failed,
            bridge_source="none",
            bridge_text=None,
            silenced=barged_in and not spoken and not reply.failed,
            task_id=None,
            injected_ids=injected_ids,
            humour_types=humour_types,
            humour_clause_indices=reply.humour_clauses[: len(humour_types)],
            raw_text=reply.text or None,
            addressee_id=addressee_id,
            channel=channel,
        )


async def _prepared(turn: TurnRecord) -> TurnRecord:
    return turn


def _from_partial(partial: PartialTranscript) -> FinalTranscript:
    """Returns the final transcript of the words the last partial holds."""
    words = partial.words
    t_start = words[0].start_ts if words else partial.ts
    t_end = partial.audio_end_ts or (words[-1].end_ts if words else partial.ts)
    return FinalTranscript(
        ts=partial.ts,
        utterance_id=partial.utterance_id,
        text=partial.text,
        raw_text=partial.raw_text or partial.text,
        words=words,
        tokens=partial.tokens,
        corrections=partial.corrections,
        t_start=t_start,
        t_end=t_end,
        mean_confidence=None,
    )


async def _one(text: str) -> AsyncIterator[SpokenClause]:
    yield SpokenClause(text=text, lane="answer")
