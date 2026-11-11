import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable

from loguru import logger

from jarvis.contracts import (
    AnswerUnit,
    EndOfTurnMode,
    FinalTranscript,
    Heard,
    HumourType,
    MindEvent,
    ResponderPort,
    SpeechInputPort,
    SpeechOutputPort,
    SpokenClause,
    SpokenResult,
    TurnRecord,
    TypedMode,
)
from jarvis.ids import new_id
from jarvis.sdk.sdk_session import ConnectionTroubleError, connection_trouble
from jarvis.sdk.usage_paused_error import UsagePausedError
from jarvis.turns.pause_recorder import PauseRecorder
from jarvis.turns.reply_runner import ReplyRunner
from jarvis.turns.speaker_runs import SpeakerRuns
from jarvis.turns.turn_recorder import TurnRecorder
from jarvis.turns.turn_state_machine import TurnStateMachine

END = object()


class CommitSequence:
    """The reply to a committed user turn, run as the current reply.

    A voice commit enters `answer_speaking`, starts the voice reply and closes the pause as
    committed. The heard words arrive as the runs of each speaker so far. The reply takes the
    voice's first line for the heard words, the pause's draft when
    its words cover them, and the line plays on the bridge lane as soon as it is ready; an empty
    line, a `<|nothing|>` draft among them, leaves the turn to the thinking and the answer. The
    reply starts the mind at commit while the final transcript pass runs, `SpeakerRuns` splits it
    into the runs of each speaker, and one user turn per run is written; the mind answers the
    last. The voice speaks the asides it phrases from the mind's thinking and the words of the
    mind's answer, on the answer lane while the reply is current. The first answer text, or the
    reply's end, tells the pause recorder that the answer has begun.

    The assistant turn holds the words of the voice's clauses, with the mind's sentences in
    `raw_text`, and addresses the person of the user turn it answers. A turn whose opening and
    answer are both `<|nothing|>` speaks nothing and writes no assistant turn. A reply that
    raises is logged at ERROR and recorded as interrupted with what the voice spoke. A mind error
    leaves the turn silent when nothing played. A reply a usage limit refuses or cuts before any
    answer speaks the gate's line. A mind that loses its connection speaks the voice's connection
    line through speech output and records the assistant turn as failed. Every reply ends by
    returning the controller to `idle`. A typed turn writes the owner's user turn and runs the
    same reply on one run of the owner marked typed; it sets `typed.on`, and the next spoken
    turn clears it. Time comes from `now`.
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
        now: Callable[[], float],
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
        self._now = now
        self._voice = responder.voice

    async def commit(self, mode: EndOfTurnMode, now: float, heard: Heard):
        """Commits the paused user turn at `now` as `mode`, `heard` being its runs so far."""
        turn_id = new_id("T")
        logger.info("Committed turn {} ({})", turn_id, mode)
        self._machine.enter("answer_speaking", now)
        self._runner.start(self.voice(turn_id, mode, heard, now))
        try:
            await self._pause.close(now, "commit", mode, turn_id, "committed")
        except Exception:
            logger.exception("Closing the pause of {} failed", turn_id)

    async def voice(self, turn_id: str, mode: EndOfTurnMode, heard: Heard, commit_ts: float):
        """Replies to the spoken turn `turn_id`, committed at `commit_ts` as `mode`."""
        self._typed.on = False
        me = asyncio.current_task()
        mind_task: asyncio.Task[None] | None = None
        opening: asyncio.Task[str] | None = None
        try:
            finals: list[FinalTranscript] = []
            turns: list[TurnRecord] = []
            broken: list[BaseException] = []
            answered: list[bool] = []
            failed: list[bool] = []
            paused: list[str] = []
            connection: list[bool] = []
            mind_text: list[str] = []
            humour_clauses: list[int] = []
            flush = asyncio.create_task(self._speech_in.flush())
            opening = asyncio.create_task(self._voice.opening(heard))
            written = asyncio.create_task(
                self._written(turn_id, mode, flush, commit_ts, finals, turns, broken)
            )
            self._responder.prepare(
                await self._recorder.conversation(commit_ts),
                " ".join(run.text for run in heard.runs),
            )
            mind, mind_task = self._ahead(
                me, written, failed, paused, connection, mind_text
            )
            clauses = self._speech(
                me, heard, opening, mind, answered, failed, humour_clauses
            )
            answer, failed_any = await self._answer(
                me, turn_id, clauses, answered, failed, paused, connection
            )
            await written
            if broken:
                raise broken[0]
            final = finals[0]
            last_word_end = final.words[-1].end_ts if final.words else final.t_end
            await self._record(
                answer,
                commit_ts,
                last_word_end,
                failed_any,
                "".join(mind_text),
                humour_clauses,
                turns[-1].person_id,
            )
        except Exception:
            logger.exception("Voice reply to {} failed", turn_id)
        finally:
            await _settle(opening)
            await self._stop_mind(mind_task)
            self._pause.answered()
            self._runner.finish(me)

    async def text(self, text: str, now: float):
        """Replies to `text`, typed at `now`."""
        self._typed.on = True
        me = asyncio.current_task()
        mind_task: asyncio.Task[None] | None = None
        opening: asyncio.Task[str] | None = None
        try:
            user_turn = await self._recorder.text_user(text, now)
            answered: list[bool] = []
            failed: list[bool] = []
            paused: list[str] = []
            connection: list[bool] = []
            mind_text: list[str] = []
            humour_clauses: list[int] = []
            heard = self._runs.owner_heard(text, now, typed=True)
            opening = asyncio.create_task(self._voice.opening(heard))
            prepared = asyncio.create_task(_prepared(user_turn))
            mind, mind_task = self._ahead(
                me, prepared, failed, paused, connection, mind_text
            )
            clauses = self._speech(
                me, heard, opening, mind, answered, failed, humour_clauses
            )
            answer, failed_any = await self._answer(
                me, user_turn.turn_id, clauses, answered, failed, paused, connection
            )
            await self._record(
                answer,
                now,
                None,
                failed_any,
                "".join(mind_text),
                humour_clauses,
                user_turn.person_id,
            )
        except Exception:
            logger.exception("Text reply failed")
        finally:
            await _settle(opening)
            await self._stop_mind(mind_task)
            self._runner.finish(me)

    async def _written(
        self,
        turn_id: str,
        mode: EndOfTurnMode,
        flush: asyncio.Task[FinalTranscript],
        commit_ts: float,
        finals: list[FinalTranscript],
        turns: list[TurnRecord],
        broken: list[BaseException],
    ) -> TurnRecord | None:
        """Returns the last user turn once the flush and its runs' writes complete.

        Returns:
            The turn the mind answers, or None on failure.
        """
        try:
            final = await flush
            finals.append(final)
            logger.debug("Final transcript of {} at {:.2f} s", turn_id, self._now() - commit_ts)
            heard = self._runs.heard(final)
            user_turns = await self._recorder.voice_user(turn_id, mode, final, heard)
        except Exception as error:
            broken.append(error)
            return None
        turns.extend(user_turns)
        return user_turns[-1]

    def _ahead(
        self,
        me: asyncio.Task[None] | None,
        prepared: Awaitable[TurnRecord | None],
        failed: list[bool],
        paused: list[str],
        connection: list[bool],
        mind_text: list[str],
    ) -> tuple[AsyncIterator[MindEvent], asyncio.Task[None]]:
        """Starts the mind on `prepared` and returns its events and the running task."""
        queue: asyncio.Queue[object] = asyncio.Queue()

        async def pump():
            try:
                turn = await prepared
                if turn is None or not self._runner.is_current(me):
                    return
                events = self._mind(
                    self._responder.mind(turn), turn, failed, paused, connection, mind_text
                )
                async for event in events:
                    queue.put_nowait(event)
            except UsagePausedError as error:
                queue.put_nowait(error)
            finally:
                queue.put_nowait(END)

        return _queued(queue), asyncio.create_task(pump())

    async def _stop_mind(self, task: asyncio.Task[None] | None):
        """Ends the mind's pump once the reply no longer reads it."""
        if task is None:
            return
        if not task.done():
            task.cancel()
        await asyncio.gather(task, return_exceptions=True)

    async def _speech(
        self,
        me: asyncio.Task[None] | None,
        heard: Heard,
        opening: Awaitable[str],
        mind: AsyncIterator[MindEvent],
        answered: list[bool],
        failed: list[bool],
        humour_clauses: list[int],
    ) -> AsyncIterator[SpokenClause]:
        """Yields the opening line, the asides and the answer clauses for the mind's events.

        `humour_clauses` collects the clause index of each humour type in the order the voice
        tags it, in the same numbering the speech output gives each non-empty clause.
        """
        if not self._runner.is_current(me):
            self._pause.answered()
            return
        said = await opening
        if not self._runner.is_current(me):
            self._pause.answered()
            return
        index = 0
        tagged = 0
        async for clause in self._voice.speak(said or None, heard, mind):
            current = None
            if clause.text.strip():
                current = index
                index += 1
            humour = self._responder.last_humour_types
            if len(humour) > tagged:
                added = len(humour) - tagged
                tagged = len(humour)
                if current is not None:
                    humour_clauses.extend([current] * added)
            answered.append(True)
            yield clause
        if self._voice.connection_trouble:
            failed.append(True)

    async def _answer(
        self,
        me: asyncio.Task[None] | None,
        turn_id: str,
        clauses: AsyncIterator[SpokenClause],
        answered: list[bool],
        failed: list[bool],
        paused: list[str],
        connection: list[bool],
    ) -> tuple[SpokenResult | None, bool]:
        try:
            answer = await self._speech_out.say(clauses, new_id("U"))
        except UsagePausedError as error:
            logger.info("Voice reply to {} paused by usage", turn_id)
            failed.append(True)
            paused.append(str(error))
            answer = None
        except Exception:
            logger.exception("Voice reply to {} failed", turn_id)
            failed.append(True)
            answer = None
        if self._runner.is_current(me):
            if paused and not answered:
                await self._speech_out.say(_one(paused[0]), new_id("U"))
            elif connection and not self._voice.connection_trouble:
                fallback = await self._speech_out.say(
                    _one(self._voice.connection_line()), new_id("U")
                )
                if answer is None or not answer.text_spoken:
                    answer = fallback
                else:
                    said = " ".join(
                        part for part in (answer.text_spoken, fallback.text_spoken) if part
                    )
                    answer = answer.model_copy(update={"text_spoken": said})
        return answer, bool(failed)

    async def _mind(
        self,
        events: AsyncIterator[MindEvent],
        turn: TurnRecord,
        failed: list[bool],
        paused: list[str],
        connection: list[bool],
        mind_text: list[str],
    ) -> AsyncIterator[MindEvent]:
        try:
            async for event in events:
                self._pause.answered()
                if isinstance(event, AnswerUnit):
                    mind_text.append(event.text)
                yield event
        except UsagePausedError as error:
            failed.append(True)
            paused.append(str(error))
            raise
        except ConnectionTroubleError as error:
            logger.warning(
                "Reply to {} lost its connection (role responder): {}", turn.turn_id, error
            )
            failed.append(True)
            connection.append(True)
        except Exception as error:
            if connection_trouble(error):
                logger.warning(
                    "Reply to {} lost its connection (role responder): {}", turn.turn_id, error
                )
                connection.append(True)
            else:
                logger.exception("Reply to {} failed", turn.turn_id)
            failed.append(True)

    async def _record(
        self,
        answer: SpokenResult | None,
        started_ts: float,
        last_word_end: float | None,
        failed: bool,
        mind_text: str,
        humour_clauses: list[int],
        addressee_id: str | None,
    ):
        injected_ids: list[str] = []
        humour_types: list[HumourType] = []
        if answer is not None:
            injected_ids = self._responder.last_injected_ids
            humour_types = self._responder.last_humour_types
        spoken = answer is not None and bool(answer.text_spoken)
        results = [answer] if spoken else []
        await self._recorder.reply(
            results,
            started_ts,
            last_word_end,
            end_of_turn_mode=None,
            filler=None,
            failed=failed,
            bridge_source="none",
            bridge_text=None,
            task_id=None,
            injected_ids=injected_ids,
            humour_types=humour_types,
            humour_clause_indices=list(humour_clauses)[: len(humour_types)],
            raw_text=mind_text or None,
            addressee_id=addressee_id,
        )


async def _settle(opening: asyncio.Task[str] | None):
    """Ends an opening query the reply no longer waits for."""
    if opening is None:
        return
    if not opening.done():
        opening.cancel()
    await asyncio.gather(opening, return_exceptions=True)


async def _queued(queue: asyncio.Queue[object]) -> AsyncIterator[MindEvent]:
    """Yields the mind's events from `queue` and raises the error among them."""
    while True:
        item = await queue.get()
        if item is END:
            return
        if isinstance(item, BaseException):
            raise item
        yield item


async def _prepared(turn: TurnRecord) -> TurnRecord:
    return turn


async def _one(text: str) -> AsyncIterator[SpokenClause]:
    yield SpokenClause(text=text, lane="answer")
