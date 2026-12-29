import asyncio
import json
import re
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Coroutine
from pathlib import Path
from typing import TYPE_CHECKING, Any

from loguru import logger

from jarvis.brain.context_assembler import ContextAssembler
from jarvis.brain.conversation import EMPTY, Conversation
from jarvis.brain.conversation_summarizer import ConversationSummarizer
from jarvis.brain.exchange import Exchange
from jarvis.brain.generation import END, Generation
from jarvis.brain.jarvis_tools import JarvisTools
from jarvis.brain.responder_session import JARVIS_PREFIX, ResponderSession
from jarvis.brain.speak_tools import SPEAK
from jarvis.brain.speech_ledger import SpeechLedger
from jarvis.brain.speech_line import SpeechLine
from jarvis.brain.turn_context import TurnContext
from jarvis.bus import EventBus
from jarvis.bus.subscription import Subscription
from jarvis.config.responder_config import ResponderConfig
from jarvis.config.turns_config import TurnsConfig
from jarvis.contracts import (
    AgentChanged,
    AnswerUnit,
    Channel,
    ConversationEnded,
    ConversationStarted,
    HandoverState,
    Line,
    MindActivity,
    Notice,
    PlaybackChanged,
    PlaybackCut,
    SignalLine,
    SystemPhase,
    ToolAnswered,
    ToolCalled,
    TurnReceived,
    TurnRecord,
)
from jarvis.personality.owner_name import OwnerName
from jarvis.sdk import ClaudeGateway
from jarvis.sdk.run_result import RunResult
from jarvis.sdk.sdk_session import ConnectionTroubleError, connection_trouble
from jarvis.sdk.session_files import SessionFiles
from jarvis.sdk.tool_call import ToolCall
from jarvis.sdk.tool_outcome import ToolOutcome
from jarvis.sdk.usage_paused_error import UsagePausedError
from jarvis.signals.reply_reader import NOTHING
from jarvis.signals.signal_renderer import SignalRenderer

if TYPE_CHECKING:
    from jarvis.reflex import Reflex
    from jarvis.turns.notices import Notices

RENDERER = SignalRenderer()
SCHEMA_TOOL = "ToolSearch"
ENTRY = re.compile(r"\n(?=\[[A-Z])")
NOTHING_HEARD = "(nothing)"
FAILURES = (UsagePausedError, ConnectionTroubleError)


class Responder:
    """System 1, the quick self: answers every turn and notice, one session per conversation.

    `listen()` takes the owner's utterance at each pause and returns a draft `Generation`;
    `answer()` releases the draft of the committed turn, asks about typed or held lines, or asks
    about the waiting notices, and streams the answer sentences. Every query runs as a task of
    its own, so a listener that goes away leaves it running. Each reply ends with `ended()` or
    `stop()`; the session and the conversation's lines then hold what happened: his words, the
    completed actions, the speech he heard and the notices that reached him. A reply is named by
    its `reply_id`, and one whose audio played whole ends when the next is asked. A reply stopped
    before any sound or finished action leaves the session, and what it carried goes with the next
    query. `drop_draft()` takes his words back.

    The session holds its `speak` calls as heard. Where he heard something else (a cut reply, a
    speak line kept for a later action, a reply the voice failed on), the next message carries
    `[Said aloud]` with what he heard. A usage or connection line joins the conversation's lines
    and reaches System 1 with them.

    A query refused while Claude usage is spent raises `UsagePausedError`, and a connection
    failure raises `ConnectionTroubleError`; the next one opens a fresh session. `learn` runs at
    each handover.
    """

    def __init__(
        self,
        gateway: ClaudeGateway,
        context: ContextAssembler,
        tools: JarvisTools,
        summarizer: ConversationSummarizer,
        config: ResponderConfig,
        settings: Path,
        bus: EventBus,
        cwd: Path,
        owner: OwnerName,
        ledger: SpeechLedger,
        turns: TurnsConfig,
        plugins: list[Path],
        notices: "Notices | None" = None,
        chrome: Callable[[], Awaitable[bool]] | None = None,
        write_roots: list[Path] | None = None,
        learn: Callable[[], object] | None = None,
        reflex: "Reflex | None" = None,
    ):
        self._gateway = gateway
        self._context = context
        self._tools = tools
        self._summarizer = summarizer
        self._config = config
        self._settings = settings
        self._bus = bus
        self._cwd = cwd
        self._owner = owner
        self._ledger = ledger
        self._step_wait_s = turns.step_wait_s
        self._plugins = plugins
        self._notices = notices
        self._chrome = chrome
        self._write_roots = write_roots or []
        self._learn = learn
        self._reflex = reflex
        self._conversation = Conversation(
            context, config, cwd, ledger, bus, self._new_session, self._summarise
        )
        self._draft: Generation | None = None
        self._reply: Generation | None = None
        self._free = asyncio.Event()
        self._free.set()
        self._running: Generation | None = None
        self._rewinding: asyncio.Task[None] | None = None
        self._unsent: list[Line] = []
        self._carry: list[str] = []
        self._opener_played = False
        self._failing = False
        self._trouble = False
        self._line_index = 0
        self._activity = (False, False, 0)
        self._agents = 0
        self._conversation_id: str | None = None
        self._origin: tuple[str | None, str | None] = (None, None)
        self._floor: Subscription | None = None
        self._floor_task: asyncio.Task[None] | None = None
        self._subscription: Subscription | None = None
        self._following: asyncio.Task[None] | None = None

    @property
    def connection_trouble(self) -> bool:
        """Returns whether the latest query ended in a spoken connection line."""
        return self._trouble

    @property
    def failing(self) -> bool:
        """Returns whether a query failed and none has completed since."""
        return self._failing

    @property
    def origin(self) -> tuple[str | None, str | None]:
        """Returns the conversation id and turn id of the latest answered turn."""
        conversation_id, turn_id = self._origin
        return (conversation_id or self._conversation_id, turn_id)

    @property
    def job_id(self) -> str:
        """Returns the job id of the current session, the run id of the notes it saves."""
        return self._conversation.job_id

    @property
    def last_result(self) -> RunResult | None:
        """Returns the `RunResult` of the latest completed query of the current session."""
        return self._conversation.last_result

    @property
    def context_tokens(self) -> int | None:
        """Returns the context size the current session's latest completed query reported."""
        result = self.last_result
        return None if result is None else result.context_tokens

    async def start(self) -> SystemPhase:
        """Opens System 1's session and starts following the conversation id.

        A session refused while usage is spent, or one that meets connection trouble, leaves
        the responder closed; the next turn asks again.

        Returns:
            `ready` once the session is open, `usage_paused` while usage is spent, and `failed`
            after connection trouble.
        """
        phase: SystemPhase = "ready"
        try:
            await self._conversation.start()
        except UsagePausedError:
            logger.info("Responder session stays closed: usage paused")
            phase = "usage_paused"
        except Exception as error:
            if not connection_trouble(error):
                raise
            logger.warning("Responder session stays closed: {}", error)
            phase = "failed"
        self._subscription = self._bus.subscribe(ConversationEnded, ConversationStarted)
        self._following = asyncio.create_task(self._follow_conversation(self._subscription))
        self._floor = self._bus.subscribe(PlaybackChanged, AgentChanged)
        self._floor_task = asyncio.create_task(self._watch_floor(self._floor))
        return phase

    async def close(self):
        """Interrupts the running query, settles the open reply and closes the session.

        An open draft or reply that nothing came of is carried in `snapshot()`, which also keeps
        the closed session's point. Each step runs for the parts that started. The live session's
        transcript stays until `delete_transcripts()`.
        """
        self._free.set()
        draft, self._draft = self._draft, None
        if draft is not None:
            draft.decide(False)
            draft.cut = True
            await self._halt(draft)
            self._set_aside(draft)
        reply, self._reply = self._reply, None
        if reply is not None:
            reply.cut = True
            await self._halt(reply, at_once=True)
        await self.stopped()
        if reply is not None:
            heard = any(line.status == "played" for line in self._lines(reply))
            if heard or reply.acted:
                await self._tell(self._stand(reply, told=heard, said=""))
            else:
                self._set_aside(reply)
        unsent, self._unsent = self._unsent, []
        self._conversation.carry(self._context.speech(unsent))
        try:
            if self._floor is not None:
                self._floor.close()
                self._floor = None
            if self._floor_task is not None:
                floor_task, self._floor_task = self._floor_task, None
                await floor_task
            if self._subscription is not None:
                self._subscription.close()
                self._subscription = None
            if self._following is not None:
                following, self._following = self._following, None
                await following
        finally:
            await self._conversation.close()

    def delete_transcripts(self):
        """Deletes the transcripts of the sessions `close()` ended."""
        self._conversation.delete_transcripts()

    def snapshot(self) -> HandoverState:
        """Returns the history a reload restores."""
        return self._conversation.snapshot()

    def restore(self, state: HandoverState, conversation_id: str):
        """Sets the history from `state` and the conversation it belongs to, before `start`."""
        self._conversation.restore(state)
        self._origin = (conversation_id, None)

    def resume_turn(self, turn_id: str):
        """Sets the answered turn of the open conversation to `turn_id`."""
        self._origin = (self._origin[0], turn_id)

    def failure_line(self, error: Exception) -> str:
        """Returns the line said for the failed query `error` and records it as said.

        Spent usage says `error` itself; connection trouble says the next connection line.
        """
        if isinstance(error, UsagePausedError):
            line = str(error)
        else:
            lines = self._config.connection_line
            self._line_index += 1
            line = lines[(self._line_index - 1) % len(lines)].format(owner=self._owner.label)
            self._trouble = True
        self._conversation.carry(_said_aloud(line))
        return line

    def record_action(self, name: str, args: dict[str, Any], result: str):
        """Adds the tool call `name` with `args` and its `result` to the running exchange."""
        if self._running is None or name == SPEAK:
            return
        self._running.acted = self._running.acted or name != SCHEMA_TOOL
        call = f"{name}({json.dumps(args, ensure_ascii=False)}) -> {' '.join(result.split())}"
        self._running.exchange.actions.append(
            RENDERER.render([SignalLine(tag="Action", label=None, text=call)])
        )

    def listen(self, line: Line, utterance_id: str, audio_end_ts: float) -> Generation:
        """Returns the draft reply to `line`, the utterance `utterance_id` so far.

        `line` covers the audio up to `audio_end_ts`. The draft replaces the one before it.
        """
        self.drop_draft()
        conversation_id = self._origin[0] or self._conversation_id
        draft = Generation(Exchange(self._bus, always=False), conversation_id, [line], utterance_id)
        if conversation_id is not None:
            draft.exchange.bind(conversation_id, utterance_id)
        self._draft = draft
        logger.debug(
            "Draft started: gen={} utt={} audio_end_ts={:.2f} words={}",
            draft.gen,
            utterance_id,
            audio_end_ts,
            len(line.text.split()),
        )
        self._start(draft, "voice")
        return draft

    def hold(self, held: bool):
        """Holds the tool calls of the running reply while `held`, and releases them when not."""
        if held:
            self._free.clear()
        else:
            self._free.set()

    def expect_more(self):
        """Prepares the rewind of the draft: the owner speaks again."""
        self._conversation.expect(True)

    def drop_draft(self):
        """Drops the owner's words: the draft and its words leave the session."""
        self._conversation.expect(False)
        draft, self._draft = self._draft, None
        if draft is None:
            return
        logger.debug("Draft dropped: gen={}", draft.gen)
        draft.decide(False)
        draft.cut = True
        draft.supersede()
        self._then(self._withdraw(draft))

    def answer(
        self,
        conversation_id: str,
        reply_id: str,
        turn: TurnRecord | None = None,
        lines: list[Line] | None = None,
        draft: Generation | None = None,
    ) -> AsyncIterator[AnswerUnit]:
        """Starts the reply to a committed turn, or to the notices, and streams its sentences.

        Args:
            conversation_id: The conversation the reply belongs to.
            reply_id: The id of the reply, carried by its tool events.
            turn: The turn the reply answers; None for the turn about the notices.
            lines: The owner's words of the turn, oldest first.
            draft: The draft of the turn's utterance, released while it is the open one.

        Returns:
            The sentences as System 1 writes them; a failed query raises after them. A
            `<|nothing|>` reply to the notices yields nothing. With no notice waiting, nothing
            is sent.
        """
        if (
            turn is not None
            and draft is not None
            and draft is self._draft
            and draft.conversation_id in (None, conversation_id)
        ):
            self._draft = None
            self._end_played()
            self._release(draft, turn, reply_id)
            return self._read(draft)
        self.drop_draft()
        self._end_played()
        generation = Generation(
            Exchange(self._bus, always=turn is not None), conversation_id, list(lines or [])
        )
        generation.reply_id = reply_id
        self._reply = generation
        if turn is None:
            self._start(generation, None)
        else:
            generation.exchange.bind(conversation_id, turn.turn_id)
            self._start(generation, turn.channel, turn)
        return self._read(generation)

    async def ended(self, reply_id: str, played_ids: list[str]):
        """Ends the reply `reply_id`, whose speech ran to its end.

        `played_ids` are the lines that played. Its notices are told when it was heard or its
        query succeeded.
        """
        self._ledger.played(played_ids)
        reply = self._reply
        if reply is None or reply.reply_id != reply_id:
            return
        self._reply = None
        await self._tell(self._stand_played(reply, heard_any=bool(played_ids)))

    async def stop(self, reply_id: str = "", cut: PlaybackCut | None = None):
        """Stops the open draft and the reply `reply_id` at a barge-in and returns at once.

        `cut` is where playback stopped, None when nothing played. A draft is interrupted and
        stays the draft. A reply's later tool calls are denied; an executing one finishes, and
        the session is rewound, in a task the next query waits for (`stopped()`).
        """
        draft = self._draft
        if draft is not None:
            draft.decide(False)
            draft.cut = True
            self._ledger.drop([line.id for line in self._lines(draft) if line.status == "queued"])
            draft.supersede()
            self._then(self._halt(draft))
        if self._reply is not None and self._reply.reply_id == reply_id:
            self._stop_reply(self._reply, cut)

    async def stopped(self):
        """Waits for the rewinds in progress."""
        if self._rewinding is not None:
            await asyncio.wait([self._rewinding])

    def _stand_played(self, reply: Generation, heard_any: bool) -> list[Notice]:
        """Adds the lines of `reply`, which played to its end, and returns the notices it told."""
        said = "".join(unit for unit in reply.units if NOTHING not in unit)
        heard = "" if said.strip() and not heard_any else None
        return self._stand(reply, told=heard_any or not reply.failed, said=said, heard=heard)

    def _end_played(self):
        """Ends the open reply ahead of the next: its audio has all played."""
        reply, self._reply = self._reply, None
        if reply is None:
            return
        lines = [line.id for line in self._lines(reply)]
        self._ledger.played(lines)
        self._then(self._tell(self._stand_played(reply, heard_any=bool(lines))))

    def _release(self, draft: Generation, turn: TurnRecord, reply_id: str):
        """Commits `draft` as the reply to `turn`."""
        logger.debug(
            "Draft released: gen={} utt={} turn={}", draft.gen, turn.utterance_id, turn.turn_id
        )
        self._conversation.expect(False)
        draft.decide(True)
        draft.reply_id = reply_id
        self._reply = draft
        self._origin = (turn.conversation_id, turn.turn_id)
        draft.exchange.bind(turn.conversation_id, turn.utterance_id)
        events, draft.tool_events = draft.tool_events, []
        for event in events:
            self._bus.publish(event.model_copy(update={"reply_id": reply_id}))
        if draft.cut:
            self._stop_reply(draft, None)

    def _start(
        self, generation: Generation, channel: Channel | None, turn: TurnRecord | None = None
    ):
        generation.task = asyncio.create_task(self._run(generation, channel, turn))
        generation.task.add_done_callback(lambda _: generation.finish())

    async def _run(self, generation: Generation, channel: Channel | None, turn: TurnRecord | None):
        """Sends the query of `generation` and queues its sentences.

        `channel` is how his words came, None for the turn about the notices; `turn` is the
        stored turn of a typed or held line.
        """
        session: ResponderSession | None = None
        try:
            await self.stopped()
            async with self._conversation.lock:
                if generation.unprompted and not self._news():
                    return
                if turn is not None:
                    self._origin = (turn.conversation_id, turn.turn_id)
                elif generation.unprompted and self._origin[0] != generation.conversation_id:
                    self._origin = (generation.conversation_id, None)
                generation.earlier, self._unsent = self._unsent, []
                session = await self._conversation.connected()
                words = [*generation.earlier, *generation.lines]
                speakers = [] if channel is None else self._context.speakers(channel)
                speech = self._context.speech(words)
                context = EMPTY
                if channel is not None:
                    before = time.time() if turn is None else turn.t_start
                    context = await self._context.for_turn(
                        generation.conversation_id or "", before, words
                    )
                generation.news = self._news()
                news = [notice.text for notice in generation.news]
                shown = [line for line in ENTRY.split(context.text) if line]
                generation.exchange.context = [*news, *speakers, *speech, *shown]
                if generation.unprompted:
                    ref = generation.news[0].key
                    generation.exchange.bind(generation.conversation_id, ref)
                else:
                    ref = generation.utterance_id or turn.turn_id
                opener = None
                if generation.utterance_id is not None:
                    opener = await self._opener(generation, context.previous_line)
                await self._query(
                    generation, session, [*news, *speakers, *speech], context, ref, opener
                )
        except Exception as error:
            if connection_trouble(error):
                error = ConnectionTroubleError(str(error))
            generation.failed = True
            generation.queue.put_nowait(error)
            if not isinstance(error, FAILURES):
                logger.opt(exception=error).error("Query failed: gen={}", generation.gen)
                return
            logger.warning("Query failed (role responder): {}", error)
            self._failing = True
            if session is not None:
                await self._conversation.drop(session)

    async def _query(
        self,
        generation: Generation,
        session: ResponderSession,
        lines: list[str],
        context: TurnContext,
        ref: str,
        opener: str | None,
    ):
        """Sends `lines` with `context` to `session` and queues the answer's sentences."""
        generation.caught_up = self._conversation.begin(session)
        head = ""
        if generation.caught_up:
            head = "Before this message, the conversation went on:\n{}\n\n".format(
                "\n".join(generation.caught_up)
            )
        sent = head + "\n".join(lines)
        generation.mark = self._ledger.mark()
        generation.session = session
        logger.debug(
            "Query sent: gen={} ref={} session={} anchor={} chars={}",
            generation.gen,
            ref,
            session.session_id,
            None if session.point is None else session.point[1],
            len(sent),
        )
        self._running = generation
        self._signal()
        before = session.result
        started_ts = time.monotonic()
        try:
            async for unit in session.stream(sent, context, opener):
                if generation.cut:
                    continue
                if not generation.units:
                    logger.debug(
                        "First sentence: gen={} took_s={:.2f}",
                        generation.gen,
                        time.monotonic() - started_ts,
                    )
                generation.units.append(unit.text)
                generation.queue.put_nowait(unit)
                generation.mark_ready("nothing" if NOTHING in unit.text else "words")
        finally:
            self._running = None
            self._signal()
        result = session.result
        answered = "".join(generation.units).strip()
        if not answered and not generation.cut and (result is before or result.is_error):
            raise ConnectionTroubleError(
                f"System 1's reply to {ref} ended without an answer: {result!r}"
            )
        if result is not None:
            self._trouble = self._failing = False

    async def _read(self, generation: Generation) -> AsyncIterator[AnswerUnit]:
        """Yields the queued sentences of `generation`."""
        while (item := await generation.queue.get()) is not END:
            if isinstance(item, BaseException):
                raise item
            if not (generation.unprompted and NOTHING in item.text):
                yield item

    async def _halt(self, generation: Generation, at_once: bool = False):
        """Ends the query of `generation`; a committed one lets its executing call finish."""
        task = generation.task
        if task.done():
            return
        if generation.session is None:
            task.cancel()
        elif generation.committed and not at_once:
            await generation.session.interrupt_after_step(self._step_wait_s)
        else:
            await generation.session.interrupt()
        await asyncio.gather(task, return_exceptions=True)

    def _stop_reply(self, reply: Generation, cut: PlaybackCut | None):
        """Cuts the open `reply` at `cut` and queues what becomes of it.

        A cut of a reply with no sentence of its own, the connection line, is a silent one.
        """
        self._reply = None
        self._opener_played = False
        self._played_by(cut)
        if not reply.units:
            cut = None
        unfinished = not reply.task.done() or any(
            line.status == "queued" for line in self._lines(reply)
        )
        reply.cut = True
        logger.debug("Reply stops: gen={} heard={}", reply.gen, cut is not None)
        self._then(self._finish_stop(reply, cut, unfinished))

    async def _finish_stop(self, reply: Generation, cut: PlaybackCut | None, unfinished: bool):
        """Withdraws a stopped `reply` nothing came of, or keeps what happened of it."""
        await self._halt(reply)
        if cut is None and not reply.acted:
            await self._withdraw(reply)
            return
        if unfinished and reply.session is not None:
            played = {line.id for line in self._ledger.between(0) if line.status == "played"}
            calls = {line.tool_use_id: line.id for line in self._lines(reply)}
            await self._conversation.keep(reply.session, played, calls)
        said = "" if cut is None else cut.spoken_prefix
        heard = said if unfinished and (said or self._lines(reply)) else None
        await self._tell(self._stand(reply, told=cut is not None, said=said, heard=heard))

    async def _withdraw(self, generation: Generation):
        """Takes a query nothing came of out of the session; what it carried goes again."""
        await self._halt(generation)
        gone = [line.id for line in self._lines(generation)]
        self._keep_words(generation)
        await self._conversation.withdraw(generation.session, generation.caught_up, gone)

    def _set_aside(self, generation: Generation):
        """Carries what a query nothing came of held, the session staying closed."""
        self._keep_words(generation)
        self._conversation.put_back(generation.session, generation.caught_up)

    def _keep_words(self, generation: Generation):
        """Holds the committed words of `generation` for the next query."""
        own = generation.lines if generation.committed else []
        self._unsent[:0] = [*generation.earlier, *own]

    def _stand(
        self, reply: Generation, told: bool, said: str, heard: str | None = None
    ) -> list[Notice]:
        """Adds the lines of `reply`, which is over, and returns the notices it has told.

        The lines are its notices when `told`, his words and what was `said` aloud. `heard` is
        what he heard where the session holds something else, empty for none of it, and None
        where the session is right.
        """
        self._opener_played = False
        news = reply.news if told else []
        speech = self._context.speech([*reply.earlier, *reply.lines])
        aloud = _said_aloud(said)
        self._conversation.join(
            [*(notice.text for notice in news), *speech, *aloud],
            reply.session,
            [] if heard is None else _said_aloud(heard or NOTHING_HEARD),
        )
        if reply.session is None:
            return news
        exchange, drafted = reply.exchange, reply.utterance_id is not None
        exchange.said = aloud
        if drafted:
            exchange.context[:0], self._carry = self._carry, []
        exchange.end()
        if drafted and not exchange.published:
            waiting = [] if told else [notice.text for notice in reply.news]
            self._carry = [line for line in exchange.context if line not in waiting]
        return news

    async def _tell(self, news: list[Notice]):
        if news:
            await self._notices.told(news)

    def _then(self, work: Coroutine[Any, Any, None]):
        """Runs `work` on the session after the work already queued on it."""
        before = self._rewinding

        async def run():
            if before is not None:
                await asyncio.wait([before])
            try:
                await work
            except Exception:
                logger.exception("Rewinding System 1's session failed")

        self._rewinding = asyncio.create_task(run())

    async def _opener(self, draft: Generation, previous_line: str | None) -> str | None:
        """Returns the reflex opener for the words of `draft`, or None.

        The reflex runs while no opener has played in the reply that is under way.
        `previous_line` is the assistant's previous line of the conversation, or None.
        """
        if self._reflex is None or self._opener_played:
            return None
        words = " ".join(line.text for line in [*draft.earlier, *draft.lines])
        found = await self._reflex.opener(words, previous_line, draft.utterance_id)
        draft.opened = found is not None
        return None if found is None else found.text

    def _played_by(self, cut: PlaybackCut | None):
        """Marks as played the lines the playback `cut` shows played in full."""
        if cut is None:
            return
        self._ledger.played(cut.played_ids)
        ids = [line.id for line in self._ledger.between(0)]
        if cut.speech_id in ids:
            self._ledger.played(ids[: ids.index(cut.speech_id)])

    def _lines(self, generation: Generation) -> list[SpeechLine]:
        """Returns the ledger lines of the latest query, `generation`."""
        return [] if generation.session is None else self._ledger.between(generation.mark)

    def _news(self) -> list[Notice]:
        return [] if self._notices is None else self._notices.waiting(time.time())

    async def _watch_floor(self, subscription: Subscription):
        """Follows the playback and the agents.

        An opener counts as played once audio starts, and each agent change updates the running
        count `MindActivity` carries.
        """
        async for event in subscription:
            generation = self._reply or self._draft
            if isinstance(event, AgentChanged):
                self._agents = event.running_count
                self._signal()
            elif event.playing and event.utterance_id is not None and generation:
                self._opener_played = self._opener_played or generation.opened

    def _signal(self):
        """Publishes `MindActivity` when a generation, a tool call or the agent count changes."""
        session = self._conversation.session
        state = (
            self._running is not None,
            session is not None and session.tool_running,
            self._agents,
        )
        if state != self._activity:
            self._activity = state
            self._bus.publish(
                MindActivity(ts=time.time(), generating=state[0], tool=state[1], agents=state[2])
            )

    def _tool_started(self, name: str):
        """Marks the draft ready at its first tool call."""
        generation = self._running
        if generation is not None and not generation.committed and name != SCHEMA_TOOL:
            generation.mark_ready("tool")
        self._signal()

    def _tool_done(self):
        self._signal()

    def _tool_called(self, call: ToolCall):
        self._tool_event(
            ToolCalled(
                ts=time.time(),
                reply_id=self._reply_id(),
                call_id=call.id,
                name=call.name.removeprefix(JARVIS_PREFIX),
                args=json.dumps(call.input, ensure_ascii=False),
            )
        )

    def _tool_answered(self, outcome: ToolOutcome):
        self._tool_event(
            ToolAnswered(
                ts=time.time(),
                reply_id=self._reply_id(),
                call_id=outcome.tool_use_id,
                result=" ".join(outcome.text.split()),
                failed=outcome.is_error,
            )
        )

    def _reply_id(self) -> str:
        return "" if self._running is None else self._running.reply_id

    def _tool_event(self, event: ToolCalled | ToolAnswered):
        """Publishes a tool event as its reply commits.

        The event publishes at once when the running reply has committed. It is held while that
        reply is undecided and dropped once it is superseded.
        """
        generation = self._running
        if generation is None:
            return
        if generation.committed:
            self._bus.publish(event)
        elif not generation.decided.is_set():
            generation.tool_events.append(event)

    async def _cleared(self) -> bool:
        """Returns whether a tool call may run: no hold, a committed turn and an uncut reply."""
        generation = self._running
        if generation is None:
            return True
        committed = await generation.cleared()
        await self._free.wait()
        return committed and not generation.cut

    def _received(self):
        """Publishes `TurnReceived` for the utterance of the running reply."""
        generation = self._running
        if generation is None or generation.utterance_id is None:
            return
        self._bus.publish(TurnReceived(ts=time.time(), utterance_id=generation.utterance_id))

    async def _summarise(self, summary: str | None, aged: list[str], job_id: str) -> str | None:
        if self._learn is not None:
            self._learn()
        return await self._summarizer.summarize(summary, aged, job_id)

    def _new_session(self, job_id: str, files: SessionFiles) -> ResponderSession:
        return ResponderSession(
            self._gateway,
            self._tools,
            self._ledger,
            self._config,
            self._settings,
            self._cwd,
            job_id,
            self._tool_started,
            self._tool_done,
            self._cleared,
            self.record_action,
            self._tool_called,
            self._tool_answered,
            self._received,
            self._plugins,
            chrome=self._chrome,
            write_roots=self._write_roots,
            files=files,
        )

    async def _follow_conversation(self, subscription: Subscription):
        async for event in subscription:
            if isinstance(event, ConversationStarted):
                self._conversation_id = event.conversation_id
            else:
                self._conversation_id = None
                self._origin = (None, None)


def _said_aloud(said: str) -> list[str]:
    """Returns the `[Said aloud]` line of `said`, or nothing when it holds no words."""
    if not said.strip():
        return []
    return [RENDERER.render([SignalLine(tag="Said aloud", label=None, text=said.rstrip())])]
