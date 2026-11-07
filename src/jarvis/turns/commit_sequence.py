import asyncio
from collections.abc import AsyncIterator, Callable

from loguru import logger

from jarvis.contracts import (
    EndOfTurnMode,
    HumourType,
    ResponderPort,
    SpeechInputPort,
    SpeechOutputPort,
    SpokenResult,
    TurnRecord,
)
from jarvis.ids import new_id
from jarvis.turns.bridge_feed import BridgeFeed
from jarvis.turns.pause_recorder import PauseRecorder
from jarvis.turns.reply_runner import ReplyRunner
from jarvis.turns.text_stream import once
from jarvis.turns.turn_recorder import TurnRecorder
from jarvis.turns.turn_state_machine import TurnStateMachine


class CommitSequence:
    """The reply to a committed user turn, run as the current reply.

    A voice commit enters `bridge_speaking` with a bridge feed and `answer_speaking` without one,
    starts the voice reply and closes the pause as committed. The voice reply starts the final
    transcript pass and, beside it, the context of the turn from the words heard and the line
    the bridge hands out for them; the line plays on the bridge lane as soon as it exists. Once
    the pass is done it writes the user turn and streams the responder's reply, which continues
    from the line, on the answer lane while the reply is current. A turn whose bridge line is its
    whole social reply streams nothing further. The end of the bridge line, or its absence,
    moves `bridge_speaking` to `answer_speaking`. The first answer text, or the reply's end,
    tells the pause recorder that the answer has begun.

    The assistant turn holds the words of the answer; a floor-taking line before it is kept as
    `bridge_text` and counts toward the latency to first audio. A reply that raises is logged at
    ERROR and recorded as interrupted with what the mind spoke; when it spoke nothing, the
    bridge's lost-thread line plays on the bridge lane and stays out of the record. Every reply
    ends by returning the controller to `idle`. A typed turn writes the user turn and runs the
    same reply, with the bridge line written first. Time comes from `now`.
    """

    def __init__(
        self,
        machine: TurnStateMachine,
        runner: ReplyRunner,
        recorder: TurnRecorder,
        pause: PauseRecorder,
        feed: BridgeFeed | None,
        speech_in: SpeechInputPort | None,
        speech_out: SpeechOutputPort,
        responder: ResponderPort,
        now: Callable[[], float],
    ):
        self._machine = machine
        self._runner = runner
        self._recorder = recorder
        self._pause = pause
        self._feed = feed
        self._speech_in = speech_in
        self._speech_out = speech_out
        self._responder = responder
        self._now = now

    async def commit(self, mode: EndOfTurnMode, now: float, heard: str):
        """Commits the paused user turn at `now` as `mode`, `heard` being its words so far."""
        turn_id = new_id("T")
        logger.info("Committed turn {} ({})", turn_id, mode)
        self._machine.enter("bridge_speaking" if self._feed else "answer_speaking", now)
        self._runner.start(self.voice(turn_id, mode, heard, now))
        await self._pause.close(now, "commit", mode, turn_id, "committed")

    async def voice(self, turn_id: str, mode: EndOfTurnMode, heard: str, commit_ts: float):
        """Replies to the spoken turn `turn_id`, committed at `commit_ts` as `mode`."""
        me = asyncio.current_task()
        try:
            flush = asyncio.create_task(self._speech_in.flush())
            self._responder.prepare(await self._recorder.conversation(commit_ts), heard)
            line, bridge_say = await self._floor(heard, commit_ts, me)
            final = await flush
            logger.debug("Final transcript of {} at {:.2f} s", turn_id, self._now() - commit_ts)
            user_turn = await self._recorder.voice_user(turn_id, mode, final)
            answer, failed = await self._answer(me, user_turn, line)
            bridge = await bridge_say if bridge_say is not None else None
            last_word_end = final.words[-1].end_ts if final.words else final.t_end
            await self._record(answer, bridge, line, commit_ts, last_word_end, failed)
        except Exception:
            logger.exception("Voice reply to {} failed", turn_id)
        finally:
            self._pause.answered()
            self._runner.finish(me)

    async def text(self, text: str, now: float):
        """Replies to `text`, typed at `now`."""
        me = asyncio.current_task()
        try:
            user_turn = await self._recorder.text_user(text, now)
            line, bridge_say = await self._floor(text, now, me)
            answer, failed = await self._answer(me, user_turn, line)
            bridge = await bridge_say if bridge_say is not None else None
            await self._record(answer, bridge, line, now, None, failed)
        except Exception:
            logger.exception("Text reply failed")
        finally:
            self._runner.finish(me)

    async def _floor(
        self, heard: str, ts: float, me: asyncio.Task[None] | None
    ) -> tuple[str | None, asyncio.Task[SpokenResult] | None]:
        line = await self._feed.floor(heard, ts) if self._feed is not None and heard else None
        logger.info("Floor line {:.2f} s after the commit: {!r}", self._now() - ts, line)
        if line is None or not self._runner.is_current(me):
            self._bridge_played(me)
            return None, None
        bridge_say = asyncio.create_task(self._speech_out.say(once(line), "bridge", new_id("U")))
        bridge_say.add_done_callback(lambda _: self._bridge_played(me))
        return line, bridge_say

    async def _answer(
        self, me: asyncio.Task[None] | None, user_turn: TurnRecord, line: str | None
    ) -> tuple[SpokenResult | None, bool]:
        if not self._runner.is_current(me):
            self._pause.answered()
            return None, False
        failed: list[bool] = []
        reply = self._guarded(self._responder.respond(user_turn, line), user_turn, failed)
        answer = await self._speech_out.say(reply, "answer", new_id("U"))
        if failed and not answer.text_spoken and self._runner.is_current(me):
            if (lost := await self._lost(user_turn)) is not None:
                await self._speech_out.say(once(lost), "bridge", new_id("U"))
        return answer, bool(failed)

    async def _guarded(
        self, reply: AsyncIterator[str], turn: TurnRecord, failed: list[bool]
    ) -> AsyncIterator[str]:
        try:
            async for chunk in reply:
                if chunk.strip():
                    self._pause.answered()
                yield chunk
        except Exception:
            logger.exception("Reply to {} failed", turn.turn_id)
            failed.append(True)
        finally:
            self._pause.answered()

    async def _lost(self, turn: TurnRecord) -> str | None:
        if self._feed is None:
            return None
        try:
            return await self._feed.lost(turn.text, self._now())
        except Exception:
            logger.exception("The lost-thread line for {} failed", turn.turn_id)
            return None

    async def _record(
        self,
        answer: SpokenResult | None,
        bridge: SpokenResult | None,
        line: str | None,
        started_ts: float,
        last_word_end: float | None,
        failed: bool,
    ):
        injected_ids: list[str] = []
        humour_types: list[HumourType] = []
        if answer is not None:
            injected_ids = self._responder.last_injected_ids
            humour_types = self._responder.last_humour_types
        filler = bridge
        results = [answer] if answer is not None and answer.text_spoken else []
        social = self._feed is not None and self._feed.answered(line)
        if not results and bridge is not None and social and not failed:
            results, filler = [bridge], None
        await self._recorder.reply(
            results,
            started_ts,
            last_word_end,
            end_of_turn_mode=None,
            filler=filler,
            failed=failed,
            bridge_source="haiku_speculative" if line is not None else "none",
            bridge_text=line if filler is not None else None,
            task_id=None,
            injected_ids=injected_ids,
            humour_types=humour_types,
        )

    def _bridge_played(self, task: asyncio.Task[None] | None):
        if self._runner.is_current(task) and self._machine.state == "bridge_speaking":
            self._machine.enter("answer_speaking", self._now())
