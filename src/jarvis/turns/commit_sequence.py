import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable

from loguru import logger

from jarvis.contracts import (
    AnswerUnit,
    Channel,
    EndOfTurnMode,
    FinalTranscript,
    Heard,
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
from jarvis.turns.queued_speech import QueuedItem, QueuedSpeech
from jarvis.turns.reply_runner import ReplyRunner
from jarvis.turns.speaker_runs import SpeakerRuns
from jarvis.turns.spoken_reply import SpokenReply
from jarvis.turns.turn_recorder import TurnRecorder
from jarvis.turns.turn_state_machine import TurnStateMachine


async def _no_steer(task_id: str, text: str) -> str:
    return ""


class CommitSequence:
    """The reply to a committed user turn, run as the current reply.

    A voice commit enters `answer_speaking`, starts the reply and closes the pause as committed.
    The reply closes the speech input's utterance on the transcript the reply started at the
    pause read, and the responder's `mind` adopts that reply when the committed turn's speech
    lines equal its own. `SpeakerRuns` splits the transcript into the runs of each speaker and
    one user turn per run is written; the mind answers the last. The voice speaks the answer
    sentences as the mind wrote them, on the answer lane while the reply is current. The reply's
    end tells the pause recorder that the answer has ended.

    A steer, routed by the reply runner, drops the sentences that wait, lets the playing sentence
    finish and speaks the steered answer as the next utterance of the same reply. The assistant
    turn holds the words of every utterance, with the mind's sentences in `raw_text`, and
    addresses the person of the user turn it answers; it carries `end_of_turn_mode="repair"`
    when a steered answer spoke. Each thought a steer delivered reaches `resolved` after the
    record attempt in every outcome: `voiced` with the written turn's id when its segment spoke,
    `declined` when its segment ended with `<|nothing|>`, and `None` when a stop closed the reply
    before its segment spoke. A turn whose answer is `<|nothing|>` speaks nothing and writes
    no assistant turn. A reply cut before any word played writes no assistant turn. A reply
    that raises is logged at ERROR and recorded as
    interrupted with what was spoken. A mind error leaves the turn silent when nothing played.
    A reply a usage limit refuses or cuts before any answer speaks the gate's
    line. A mind that loses its
    connection speaks the responder's connection line through speech output and records the
    assistant turn as failed. Every reply ends by returning the controller to `idle`. A typed
    turn writes the owner's user turn and runs the same reply on one run of the owner marked
    typed; it sets `typed.on`, and the next spoken turn clears it. A reply written as text
    records its assistant turn on the text channel. Time comes from `now` and waits from
    `sleep`.

    Every reply to a turn takes the speech `held` during the replies before it: each held
    utterance and typed line becomes its own user turn, oldest first, written before the turn
    the reply answers, and the mind answers them all in one query that reads the runs of every
    one of them, in order, as the speakers of its turn. A spoken turn that carries held speech
    leaves the reply started at the pause unadopted. A spoken turn with no words returns its held
    speech to the hold, as does a write that fails. Each held turn keeps its own speaker, and
    the owner checks read the request turn's own runs. `queued` replies to the held speech alone,
    and `write_held` writes it with no reply. `to_worker` writes the owner's speech as turns
    addressed to a worker and sends it through `steer` as a task that follows the worker's
    earlier sends.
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
        held: QueuedSpeech,
        now: Callable[[], float],
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        steer: Callable[[str, str], Awaitable[str]] = _no_steer,
    ):
        self._steer = steer
        self._sends: dict[str, asyncio.Task[None]] = {}
        self._held = held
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
        speech_end_ts: float | None,
        final: FinalTranscript,
    ):
        """Commits the paused user turn at `now` as `mode`, on the transcript `final`.

        `speech_end_ts` is the VAD stop time of the speech the turn covers.
        """
        turn_id = new_id("T")
        logger.info("Committed turn {} ({})", turn_id, mode)
        self._machine.enter("answer_speaking", now)
        self._runner.start(
            self.voice(
                turn_id,
                mode,
                final,
                commit_ts=now,
                speech_end_ts=speech_end_ts,
            )
        )
        try:
            await self._pause.close(now, "commit", mode, turn_id, "committed")
        except Exception:
            logger.exception("Closing the pause of {} failed", turn_id)

    async def to_worker(self, final: FinalTranscript, heard: Heard, task_id: str):
        """Delivers the owner's speech `final` to the worker `task_id` and returns to `idle`.

        The speech is written as the user turns of `heard` with `task_id` set and no end-of-turn
        mode, the pause closes as committed and the words go through the steer callable.
        """
        now = self._now()
        try:
            turns = await self._recorder.voice_user(new_id("T"), None, final, heard, task_id)
            self._speech_in.close(final)
            await self._pause.close(now, "commit", None, turns[-1].turn_id, "committed")
            self._pause.answered()
            self._send(task_id, final.text)
        except Exception:
            logger.exception("Delivery to worker {} failed", task_id)
        finally:
            self._machine.enter("idle", now)

    def _send(self, task_id: str, text: str):
        """Starts the steer of `text` after the worker's earlier sends and returns at once."""
        previous = self._sends.get(task_id)
        task = asyncio.create_task(self._steered(task_id, text, previous))
        self._sends[task_id] = task
        task.add_done_callback(
            lambda done: self._sends.get(task_id) is done and self._sends.pop(task_id)
        )

    async def _steered(self, task_id: str, text: str, previous: asyncio.Task[None] | None):
        if previous is not None:
            await asyncio.wait([previous])
        try:
            logger.info("Spoken to worker {}: {}", task_id, await self._steer(task_id, text))
        except Exception:
            logger.exception("Steer of worker {} failed", task_id)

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
        reply = self._reply(me)
        record: TurnRecord | None = None
        held = self._held.take()
        try:
            finals: list[FinalTranscript] = []
            turns: list[TurnRecord] = []
            broken: list[BaseException] = []
            self._speech_in.close(final)
            written = asyncio.create_task(
                self._written(turn_id, mode, final, commit_ts, finals, turns, broken, held)
            )
            reply.start(self._mind(me, written, None if held else speech_end_ts))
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
            _, heards = await self._write_held(self._held.take(), now)
            user_turn = await self._recorder.text_user(
                text, now, new_id("U") if heards else None
            )
            if heards:
                typed = self._runs.owner_heard(text, now, typed=True)
                self._runs.join(user_turn.utterance_id, [*heards, typed])
            record = await self._turn_reply(me, reply, user_turn, now)
        except Exception:
            logger.exception("Text reply failed")
        finally:
            await reply.close()
            reply.resolve(self._resolved, None if record is None else record.turn_id)
            self._runner.finish(me)

    async def queued(self, now: float):
        """Replies at `now` to the held speech, one user turn per held item, in one query."""
        me = asyncio.current_task()
        reply = self._reply(me)
        record: TurnRecord | None = None
        try:
            turns, heards = await self._write_held(self._held.take(), now)
            turn = turns[-1]
            self._runs.join(turn.utterance_id, heards)
            self._typed.on = turn.channel == "text"
            logger.info("Replying to {} held turns in one query", len(turns))
            record = await self._turn_reply(me, reply, turn, now)
        except Exception:
            logger.exception("Queued reply failed")
        finally:
            await reply.close()
            reply.resolve(self._resolved, None if record is None else record.turn_id)
            self._runner.finish(me)

    async def _turn_reply(
        self, me: asyncio.Task[None] | None, reply: SpokenReply, turn: TurnRecord, now: float
    ) -> TurnRecord | None:
        """Answers the written `turn` at `now` and records the reply on its channel."""
        reply.start(self._mind(me, _prepared(turn)))
        results = await self._answer(me, turn.turn_id, reply)
        return await self._record(
            reply,
            results,
            now,
            None,
            turn.person_id,
            channel="text" if turn.channel == "text" else None,
        )

    async def _write_held(
        self, items: list[QueuedItem], now: float
    ) -> tuple[list[TurnRecord], list[Heard]]:
        """Writes one user turn per run of each held item and returns the turns and the runs.

        Each turn carries its own speaker. A write that raises returns `items` to the hold.
        """
        turns: list[TurnRecord] = []
        heards: list[Heard] = []
        try:
            for item in items:
                if isinstance(item, str):
                    turns.append(await self._recorder.text_user(item, now, new_id("U")))
                    heards.append(self._runs.owner_heard(item, now, typed=True))
                else:
                    final, heard = item
                    turns += await self._recorder.voice_user(new_id("T"), None, final, heard)
                    heards.append(heard)
        except Exception:
            self._held.put_back(items)
            raise
        return turns, heards

    async def write_held(self, now: float):
        """Writes every held item as its user turn at `now`, with no reply."""
        turns, _ = await self._write_held(self._held.take(), now)
        if turns:
            logger.info("Wrote {} held turns with no reply", len(turns))

    def _reply(self, me: asyncio.Task[None] | None) -> SpokenReply:
        reply = SpokenReply(
            self._speech_out,
            self._responder.voice,
            lambda: None,
            self._responder.heard,
            self._sleep,
        )
        self._runner.attach(me, reply)
        return reply

    async def _written(
        self,
        turn_id: str,
        mode: EndOfTurnMode,
        final: FinalTranscript,
        commit_ts: float,
        finals: list[FinalTranscript],
        turns: list[TurnRecord],
        broken: list[BaseException],
        held: list[QueuedItem],
    ) -> TurnRecord | None:
        """Returns the last user turn of `final` once its runs' writes complete.

        A transcript with no words records no user turn and returns `held` to the hold. The
        `held` items are written first, and their runs and the turn's are kept as the turn's
        speakers.

        Returns:
            The turn the mind answers, or None when nothing was heard or on failure.
        """
        pending = held
        try:
            if not final.text.strip():
                logger.info("Nothing heard; no turn committed")
                self._held.put_back(held)
                return None
            finals.append(final)
            logger.debug("Final transcript of {} at {:.2f} s", turn_id, self._now() - commit_ts)
            heard = self._runs.heard(final)
            pending = []
            _, heards = await self._write_held(held, commit_ts)
            user_turns = await self._recorder.voice_user(turn_id, mode, final, heard)
            if heards:
                self._runs.join(final.utterance_id, [*heards, heard])
        except Exception as error:
            self._held.put_back(pending)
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


async def _one(text: str) -> AsyncIterator[SpokenClause]:
    yield SpokenClause(text=text, lane="answer")
