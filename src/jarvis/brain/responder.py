import asyncio
import json
import re
import time
from collections import deque
from collections.abc import AsyncIterator
from pathlib import Path
from typing import TYPE_CHECKING, Any

from loguru import logger

from jarvis.brain.context_assembler import ContextAssembler
from jarvis.brain.conversation_summarizer import ConversationSummarizer
from jarvis.brain.early_reply import EarlyReply, words
from jarvis.brain.exchange import Exchange
from jarvis.brain.hearing_notes import HearingNotes
from jarvis.brain.jarvis_tools import JarvisTools
from jarvis.brain.responder_session import ResponderSession
from jarvis.brain.session_prompt import SessionPrompt
from jarvis.brain.turn_context import TurnContext
from jarvis.bus import EventBus
from jarvis.bus.subscription import Subscription
from jarvis.config.responder_config import ResponderConfig
from jarvis.contracts import (
    AnswerUnit,
    ClauseSpeakerPort,
    ConversationEnded,
    HandoverState,
    Heard,
    HumourType,
    Injection,
    SignalLine,
    SystemPhase,
    Thought,
    ThoughtPort,
    ThoughtResolved,
    TurnRecord,
)
from jarvis.ids import new_id
from jarvis.people.owner_name import OwnerName
from jarvis.sdk import ClaudeGateway
from jarvis.sdk.rolling_handover import RollingHandover
from jarvis.sdk.run_result import RunResult
from jarvis.sdk.sdk_session import ConnectionTroubleError, connection_trouble
from jarvis.sdk.usage_paused_error import UsagePausedError
from jarvis.signals.reply_reader import NOTHING
from jarvis.signals.signal_renderer import SignalRenderer

if TYPE_CHECKING:
    from jarvis.turns.speaker_runs import SpeakerRuns

RENDERER = SignalRenderer()
PRIME = "This session continues the conversation above. Reply with the single word: ready."
WARM = "Reply with the single word: ready."
EMPTY = TurnContext(text="", injected_ids=[])
END = object()
ENTRY = re.compile(r"\n(?=\[[A-Z])")
OWN_LINES = ("[Said aloud]", "[Style]", "[Second thought]", "[Background thought]")
SHOWN_INJECTIONS = ("task", "heartbeat", "intention", "question")
UNHEARD = RENDERER.render(
    [
        SignalLine(
            tag="Context",
            label=None,
            text="The person went on speaking after a pause; your reply to their unfinished "
            "words stayed unheard.",
        )
    ]
)


class Responder:
    """System 1, the quick self: answers every turn and injection, one session per conversation.

    System 1 hears each turn as paradigm lines: the `[Context]` lines of who spoke and who is
    present, then one speech line per speaker's run, read from `speakers` for a voice turn whose
    runs it built, and the owner's words for every other voice turn. It answers `<|nothing|>` for
    speech meant for someone else, calls a tool when the turn needs an action, and answers with
    speech for every other turn. `mind()` and `inject()` stream the reply as complete answer
    sentences, spoken as written. Each exchange joins the conversation's lines and the catch-up
    lines as speech, injection and `[Said aloud]` lines, so System 1 reads it at the start of its
    next prompt; a `<|nothing|>` answer joins as nothing. The `[Hearing]` line of `hearing` joins
    the context of every voice turn, and the turn context carries the queued thoughts of
    `ThoughtPort`. A query's thoughts reach `absorbed` when it yields its first sentence or ends
    without error, and return to the queue when it fails first; an adopted early reply absorbs
    its thoughts, and a withdrawn one returns them.

    `anticipate()` starts the reply at the person's pause from the words heard so far and records
    how much audio they cover; `mind()` adopts it when that audio reaches the end of the committed
    speech within `early_tolerance_ms`, and `withdraw()` interrupts it when the person speaks on,
    the next query opening with a `[Context]` line that it stayed unheard. `inject()` sends
    signal lines that carry no speech: a finished task, a heartbeat or a second thought. A second
    thought's exchange carries its `[Context]` lines, so System 2 reads where a cut stopped the
    speech.
    `steer()` interrupts the running reply, drains it to its aborted result and
    sends its injection as the next query; the reply to it streams on the running `mind()` or
    `inject()` iterator, and the interrupted query's remaining sentences are dropped. `heard()`
    sets the `[Said aloud]` text of each cut query to the words the room heard, and the exchange
    publishes once the generation ended and every cut query has that text. `heard_last()` sets
    the `[Said aloud]` text of the latest finished query to the words that played, and removes
    the line when no words played. `generating` is true while System 1 writes a reply.

    Each reply publishes `ExchangeRecorded` when System 1's generation ends: the speech and
    context lines the turn carried, one `[Action]` line per tool call with its result, and the
    `[Said aloud]` text. An `inject()` reply publishes it when it said or did something, under the
    injection's `source_ref`.

    Queries run one at a time under a lock. On `ConversationEnded` the session closes and the next
    one opens in the background with a fresh session prompt, so the next turn finds a connected
    client. A rotation that fails is logged, and the next turn opens the fresh session itself.
    Each turn's `injected_ids` are the session prompt's ids followed by the turn context's. The
    turn context leaves out every id the session prompt and the session's earlier turns hold, so
    a memory enters a session at most once; a handover or a rotation opens a session whose prompt
    starts a fresh set. A reply that ends without answer text, as an error or without a result,
    raises `RuntimeError` unless `interrupt()` or `steer()` cut it.

    A turn refused while Claude usage is spent raises `UsagePausedError` carrying the gate's
    refusal line. A limit that lands mid-turn ends the turn, raises the line when no text has
    been produced, and discards the session. A query that meets a connection, timeout or API
    failure is logged at WARNING, discards the session and raises `ConnectionTroubleError`; the
    next turn opens a fresh session. `inject()` yields the refusal line or `connection_line()` in
    those cases. `connection_trouble` is true from a spoken connection line until the next
    completed query.

    Within one conversation the context rolls; a rotation clears the conversation's lines and
    summary, so each conversation starts clean. Every exchange adds one line per speaker to the
    conversation's lines. `RollingHandover` describes the handover at `handover_at` and
    `force_at`: a new session is seeded with the summary and the most recent lines, primed with
    one query, and swapped in under the lock between two replies. The lines exchanged in the old
    session while the handover ran open the first prompt of the new session. The first handover
    ready for the live session swaps in; a handover whose source session has been replaced or
    closed closes the session it opened. A failed handover, an unusable summary among its causes,
    is logged and retried with a doubling backoff; the live session stays. A normal handover runs
    once per session, and a forced one runs again on a later reply at or above `force_at`. A
    session opened after a usage pause carries the summary and the most recent lines.
    `context_tokens` is the context size the latest reply reported.
    """

    def __init__(
        self,
        gateway: ClaudeGateway,
        context: ContextAssembler,
        tools: JarvisTools,
        summarizer: ConversationSummarizer,
        hearing: HearingNotes,
        config: ResponderConfig,
        read_roots: list[Path],
        deny: list[str],
        settings: Path,
        bus: EventBus,
        cwd: Path,
        owner: OwnerName,
        voice: ClauseSpeakerPort,
        speakers: "SpeakerRuns | None" = None,
        thoughts: ThoughtPort | None = None,
    ):
        self._speakers = speakers
        self._thoughts = thoughts
        self._gateway = gateway
        self._context = context
        self._tools = tools
        self._summarizer = summarizer
        self._voice = voice
        self._hearing = hearing
        self._config = config
        self._read_roots = read_roots
        self._deny = deny
        self._settings = settings
        self._early: EarlyReply | None = None
        self._adopted: EarlyReply | None = None
        self._deferred: set[Exchange] = set()
        self._stopping: set[asyncio.Task[None]] = set()
        self._steers: list[Injection] = []
        self._heard: deque[tuple[Exchange, int | None, int | None, str | None]] = deque()
        self._last_said: tuple[Exchange, int, int | None, str] | None = None
        self._current: Exchange | None = None
        self._generating = False
        self._trouble = False
        self._line_index = 0
        self._cut = False
        self._bus = bus
        self._cwd = cwd
        self._owner = owner
        self._lock = asyncio.Lock()
        self._opening = asyncio.Lock()
        self._origin: tuple[str | None, str | None] = (None, None)
        self._injected: list[str] = []
        self._prompt: SessionPrompt | None = None
        self._subscription: Subscription | None = None
        self._rotation: asyncio.Task[None] | None = None
        self._catch_up: list[str] = []
        self._handover: RollingHandover[ResponderSession, SessionPrompt] = RollingHandover(
            handover_at=config.handover_at,
            force_at=config.force_at,
            carry_verbatim=config.carry_verbatim,
            summarise=self._summarise,
            open_session=self._connect,
            close=lambda session: session.close(),
            prime=self._prime,
            install=self._install,
            lock=self._lock,
            label="Responder",
        )

    @property
    def voice(self) -> ClauseSpeakerPort:
        """Returns the voice that speaks the answer sentences."""
        return self._voice

    @property
    def generating(self) -> bool:
        """Returns whether System 1 writes a reply the person has heard or will hear."""
        return self._generating and self._early is None

    @property
    def connection_trouble(self) -> bool:
        """Returns whether the latest query ended in a spoken connection line."""
        return self._trouble

    @property
    def origin(self) -> tuple[str | None, str | None]:
        """Returns the conversation id and turn id of the latest answered turn."""
        return self._origin

    @property
    def job_id(self) -> str:
        """Returns the job id of the current session, the run id of the notes it saves."""
        return self._handover.job_id or ""

    @property
    def last_injected_ids(self) -> list[str]:
        """Returns the memory and trait ids injected into the latest query."""
        return self._injected

    @property
    def last_humour_types(self) -> list[HumourType]:
        """Returns the humour types the voice tagged."""
        return self._voice.last_humour_types

    @property
    def last_result(self) -> RunResult | None:
        """Returns the `RunResult` of the latest completed query of the current session."""
        session = self._handover.session
        return None if session is None else session.result

    @property
    def context_tokens(self) -> int | None:
        """Returns the context size the current session's latest completed query reported."""
        result = self.last_result
        return None if result is None else result.context_tokens

    async def start(self) -> SystemPhase:
        """Opens the session of the first conversation and starts rotating on conversation end.

        A session refused while usage is spent, or one that meets connection trouble, leaves
        the responder closed; the next turn asks again.

        Returns:
            `ready` once the session is open, `usage_paused` while usage is spent, and `failed`
            after connection trouble.
        """
        self._cwd.mkdir(parents=True, exist_ok=True)
        phase: SystemPhase = "ready"
        try:
            await self._open()
            if self._config.warm_at_start:
                await self._warm()
        except UsagePausedError:
            logger.info("Responder session stays closed: usage paused")
            phase = "usage_paused"
        except Exception as error:
            if not connection_trouble(error):
                raise
            logger.warning("Responder session stays closed: {}", error)
            phase = "failed"
        self._subscription = self._bus.subscribe(ConversationEnded)
        self._rotation = asyncio.create_task(self._rotate(self._subscription))
        return phase

    async def close(self):
        """Stops rotating and handing over, then closes the session.

        Each step runs for the parts that started.
        """
        self.withdraw()
        try:
            if self._subscription is not None:
                self._subscription.close()
                self._subscription = None
            if self._rotation is not None:
                rotation, self._rotation = self._rotation, None
                await rotation
        finally:
            await self._handover.close()

    def snapshot(self) -> HandoverState:
        """Returns the summary, the lines and the catch-up lines of the open conversation."""
        return HandoverState(
            summary=self._handover.summary,
            lines=list(self._handover.lines),
            pending=list(self._catch_up),
        )

    def restore(self, state: HandoverState, conversation_id: str):
        """Sets the history from `state` and the conversation it belongs to, before `start`."""
        self._handover.restore(state.summary, state.lines)
        self._catch_up = list(state.pending)
        self._origin = (conversation_id, None)

    def connection_line(self) -> str:
        """Returns the next connection-trouble line and records it as said."""
        lines = self._config.connection_line
        self._line_index += 1
        line = lines[(self._line_index - 1) % len(lines)].format(owner=self._owner.label)
        self._trouble = True
        said = SignalLine(tag="Said aloud", label=None, text=line)
        self._handover.lines.append(RENDERER.render([said]))
        return line

    def record_action(self, name: str, args: dict[str, Any], result: str):
        """Adds the tool call `name` with `args` and its `result` to the running exchange."""
        if self._current is None:
            return
        call = f"{name}({json.dumps(args, ensure_ascii=False)}) -> {' '.join(result.split())}"
        self._current.actions.append(
            RENDERER.render([SignalLine(tag="Action", label=None, text=call)])
        )

    def anticipate(self, heard: Heard, audio_end_ts: float):
        """Starts the reply to `heard` at a pause, replacing the earlier one.

        `heard` covers the audio up to `audio_end_ts`. The reply's events wait for the commit;
        its tool calls wait for `mind()` to adopt it.
        """
        self.withdraw()
        early = EarlyReply(
            words(heard), self._origin[0], Exchange(self._bus, always=True), audio_end_ts
        )
        early.task = asyncio.create_task(self._early_run(early, heard))
        logger.info("Early reply started, covers audio to {:.2f}", audio_end_ts)
        self._tools.hold = early.hold
        self._deferred.add(early.exchange)
        self._early = early

    def withdraw(self):
        """Drops the reply started at the pause: it is interrupted and stays unheard."""
        early, self._early = self._early, None
        if early is None:
            return
        early.withdrawn = True
        if early.thoughts:
            self._put_back(early.thoughts)
            early.thoughts = []
        if early.streaming:
            self._catch_up.append(UNHEARD)
        if not early.hold.done():
            early.hold.set_result(False)
        if self._tools.hold is early.hold:
            self._tools.hold = None
        stop = asyncio.create_task(self._stop_early(early))
        self._stopping.add(stop)
        stop.add_done_callback(self._stopping.discard)

    async def mind(
        self, turn: TurnRecord, speech_end_ts: float | None = None
    ) -> AsyncIterator[AnswerUnit]:
        """Streams System 1's reply to `turn` as complete sentences.

        `speech_end_ts` is the time the owner's speech ended, or None for a typed turn. A reply
        started at the pause streams its held events and then the rest as they arrive.
        """
        if not self._adopts(turn.conversation_id, speech_end_ts):
            async for unit in self._exchange(turn):
                yield unit
            return
        early, self._early = self._early, None
        self._adopted = early
        self._origin = (turn.conversation_id, turn.turn_id)
        self._absorb(early.thoughts)
        early.thoughts = []
        self._handover.lines.extend(early.speech)
        self._flush_early(early)
        early.exchange.bind(turn.conversation_id, turn.turn_id)
        if self._tools.hold is early.hold:
            self._tools.hold = None
        if not early.hold.done():
            early.hold.set_result(True)
        try:
            while (item := await early.queue.get()) is not END:
                if isinstance(item, BaseException):
                    raise item
                yield item
        finally:
            self._adopted = None
            early.exchange.end()

    async def inject(
        self, injection: Injection, conversation_id: str
    ) -> AsyncIterator[AnswerUnit]:
        """Streams System 1's reply to `injection` in `conversation_id`, signal lines only.

        The queued thoughts of the conversation join the query as context. A `<|nothing|>`
        reply yields nothing and joins the conversation's lines as nothing. A usage pause yields
        the refusal line and a connection failure `connection_line()`.
        """
        if self._early is not None:
            self.withdraw()
        if self._origin[0] != conversation_id:
            self._origin = (conversation_id, None)
        async with self._lock:
            try:
                session = await self._connected()
            except UsagePausedError as paused:
                yield AnswerUnit(text=str(paused))
                return
            except Exception as error:
                if not connection_trouble(error):
                    raise
                logger.warning("Responder inject could not open (role responder): {}", error)
                yield AnswerUnit(text=self.connection_line())
                return
            context = self._context.thoughts(conversation_id)
            thought_refs = [injection.source_ref] if injection.kind == "second_thought" else []
            self._injected = list(
                dict.fromkeys([*self._prompt_ids(), *thought_refs, *context.injected_ids])
            )
            exchange = Exchange(self._bus, always=False)
            if injection.kind in SHOWN_INJECTIONS:
                exchange.context = [*injection.lines, *_shown(context.text)]
            elif injection.kind == "second_thought":
                exchange.context = [
                    line for line in injection.lines if not line.startswith(OWN_LINES)
                ]
            exchange.bind(conversation_id, injection.source_ref)
            self._handover.lines.extend(injection.lines)
            spoken = False
            thoughts, absorbed = context.thoughts, False
            try:
                stream = self._stream(
                    session, "\n".join(injection.lines), context, injection.source_ref, exchange
                )
                async for unit in stream:
                    if not absorbed:
                        self._absorb(thoughts)
                        absorbed = True
                    if NOTHING in unit.text:
                        continue
                    spoken = True
                    yield unit
                if not absorbed:
                    self._absorb(thoughts)
            except UsagePausedError as paused:
                if not absorbed:
                    self._put_back(thoughts)
                await self._drop(session)
                if not spoken:
                    yield AnswerUnit(text=str(paused))
            except ConnectionTroubleError as error:
                if not absorbed:
                    self._put_back(thoughts)
                logger.warning("Responder inject failed (role responder): {}", error)
                await self._drop(session)
                if not spoken:
                    yield AnswerUnit(text=self.connection_line())
            except BaseException:
                if not absorbed:
                    self._put_back(thoughts)
                raise

    async def steer(self, injection: Injection) -> bool:
        """Interrupts the running reply and sends `injection` as its next query.

        The interrupted query is drained to its aborted result before this returns; the reply to
        `injection` streams on the running `mind()` or `inject()` iterator; the interrupted
        query's remaining sentences, queued ahead of the consumer included, are dropped.

        Returns:
            Whether a running reply took the injection; false when System 1 has nothing running.
        """
        if not self.generating:
            return False
        self._steers.append(injection)
        self._drop_queued()
        session = self._handover.session
        if session is not None:
            await session.interrupt()
        return True

    def heard(self, text: str):
        """Sets the `[Said aloud]` text of the query the latest steer cut to `text`."""
        if not self._heard:
            return
        exchange, index, at, old = self._heard.popleft()
        line = RENDERER.render([SignalLine(tag="Said aloud", label=None, text=text)])
        lines = self._handover.lines
        if index is not None and text.strip():
            exchange.said[index] = line
            if at is not None and at < len(lines) and lines[at] == old:
                lines[at] = line
        elif index is not None:
            del exchange.said[index]
            if at is not None and at < len(lines) and lines[at] == old:
                del lines[at]
        exchange.release()

    def heard_last(self, text: str):
        """Sets the `[Said aloud]` text of the latest finished query to the words that played.

        Removes the line when `text` has no words.
        """
        if self._last_said is None:
            return
        exchange, index, at, old = self._last_said
        lines = self._handover.lines
        if text.strip():
            line = RENDERER.render([SignalLine(tag="Said aloud", label=None, text=text)])
            exchange.said[index] = line
            if at is not None and at < len(lines) and lines[at] == old:
                lines[at] = line
        else:
            del exchange.said[index]
            if at is not None and at < len(lines) and lines[at] == old:
                del lines[at]
        self._last_said = None

    async def interrupt(self):
        """Interrupts the running reply of System 1, dropping pending steers, and drains it."""
        self._cut = True
        self._steers.clear()
        session = self._handover.session
        if session is not None:
            await session.interrupt()

    async def _early_run(self, early: EarlyReply, heard: Heard):
        """Runs the early reply under the lock, queueing its events and then the end marker."""
        session: ResponderSession | None = None
        try:
            async with self._lock:
                if early.withdrawn:
                    return
                session = await self._connected()
                turn = TurnRecord.model_construct(channel="voice", text=early.words)
                present = [] if self._speakers is None else self._speakers.present()
                early.speech = self._context.speech(turn, heard)
                lines = self._context.speakers(turn, heard, present)
                context = await self._context.for_turn(
                    early.conversation_id or "",
                    early.words,
                    "voice",
                    time.time(),
                    self._held(),
                )
                early.thoughts = context.thoughts
                if early.withdrawn:
                    self._put_back(early.thoughts)
                    early.thoughts = []
                    return
                early.exchange.context = [*lines, *early.speech, *_shown(context.text)]
                if self._prompt is not None:
                    self._prompt.recalled.update(context.injected_ids)
                self._injected = list(dict.fromkeys(self._prompt_ids() + context.injected_ids))
                early.streaming = True
                text = "\n".join([*lines, *early.speech])
                stream = self._stream(session, text, context, "early", early.exchange)
                first = True
                async for item in stream:
                    if first and isinstance(item, AnswerUnit):
                        first = False
                        logger.info(
                            "Early reply first text after {:.2f} s",
                            time.monotonic() - early.started_ts,
                        )
                    early.queue.put_nowait(item)
        except (UsagePausedError, ConnectionTroubleError) as error:
            if not early.withdrawn:
                logger.warning("Early reply failed (role responder): {}", error)
                early.queue.put_nowait(error)
                if session is not None:
                    await self._drop(session)
        except Exception as error:
            if not early.withdrawn:
                logger.exception("Early reply failed")
                early.queue.put_nowait(error)
        finally:
            self._deferred.discard(early.exchange)
            early.queue.put_nowait(END)

    async def _stop_early(self, early: EarlyReply):
        """Interrupts the withdrawn reply's query and waits for its run to end."""
        if early.task is None:
            return
        if early.streaming and not early.task.done():
            self._cut = True
            session = self._handover.session
            if session is not None:
                await session.interrupt()
        await asyncio.gather(early.task, return_exceptions=True)

    async def _exchange(self, turn: TurnRecord) -> AsyncIterator[AnswerUnit]:
        async with self._lock:
            session = await self._connected()
            self._origin = (turn.conversation_id, turn.turn_id)
            heard = None if self._speakers is None else self._speakers.of(turn.utterance_id)
            present = [] if self._speakers is None else self._speakers.present()
            speech = self._context.speech(turn, heard)
            lines = self._context.speakers(turn, heard, present)
            text = "\n".join([*lines, *speech])
            context = await self._context.for_turn(
                turn.conversation_id,
                turn.text,
                turn.channel,
                turn.t_start,
                self._held(),
            )
            context = self._hearing.annotate(context, turn.utterance_id)
            if self._prompt is not None:
                self._prompt.recalled.update(context.injected_ids)
            self._injected = list(dict.fromkeys(self._prompt_ids() + context.injected_ids))
            self._handover.lines.extend(speech)
            exchange = Exchange(self._bus, always=True)
            exchange.context = [*lines, *speech, *_shown(context.text)]
            exchange.bind(turn.conversation_id, turn.turn_id)
            stream = self._stream(session, text, context, turn.turn_id, exchange)
            thoughts, absorbed, spoken = context.thoughts, False, False
            try:
                async for item in stream:
                    if not absorbed:
                        self._absorb(thoughts)
                        absorbed = True
                    spoken = True
                    yield item
                if not absorbed:
                    self._absorb(thoughts)
            except UsagePausedError:
                if not absorbed:
                    self._put_back(thoughts)
                await self._drop(session)
                if not spoken:
                    raise
            except ConnectionTroubleError as error:
                if not absorbed:
                    self._put_back(thoughts)
                logger.warning("Responder query failed (role responder): {}", error)
                await self._drop(session)
                raise
            except BaseException:
                if not absorbed:
                    self._put_back(thoughts)
                raise

    async def _stream(
        self,
        session: ResponderSession,
        text: str,
        context: TurnContext,
        ref: str,
        exchange: Exchange,
        record: bool = True,
    ) -> AsyncIterator[AnswerUnit]:
        """Streams the query `text`, then the query of each steer that cut it.

        With `record` true the run adds its `[Said aloud]` lines to `exchange`, holds a cut
        query's line until `heard()` fills it, and ends the exchange; a run with `record` false
        leaves those to its consumer.
        """
        self._generating = True
        self._current = exchange
        try:
            while True:
                said, lines_before = len(exchange.said), len(self._handover.lines)
                async for unit in self._query(session, text, context, ref, exchange, record):
                    yield unit
                if not self._steers:
                    break
                if record:
                    self._hold(exchange, said, lines_before)
                steered, self._steers = self._steers, []
                lines = [line for injection in steered for line in injection.lines]
                self._handover.lines.extend(lines)
                self._injected = list(
                    dict.fromkeys(
                        [
                            *self._injected,
                            *(
                                injection.source_ref
                                for injection in steered
                                if injection.kind == "second_thought"
                            ),
                        ]
                    )
                )
                text, context = "\n".join(lines), EMPTY
        finally:
            self._generating = False
            self._current = None
            self._steers.clear()
            if record:
                exchange.end()

    async def _query(
        self,
        session: ResponderSession,
        text: str,
        context: TurnContext,
        ref: str,
        exchange: Exchange,
        record: bool,
    ) -> AsyncIterator[AnswerUnit]:
        if self._catch_up:
            text = "Before this message, the conversation went on:\n{}\n\n{}".format(
                "\n".join(self._catch_up), text
            )
            self._catch_up = []
        chunks: list[str] = []
        self._cut = False
        before = session.result
        try:
            async for unit in session.stream(text, context):
                chunks.append(unit.text)
                yield unit
        finally:
            if record:
                self._said(chunks, exchange)
        reply = "".join(chunks)
        result = session.result
        if (
            not reply.strip()
            and not self._cut
            and not self._steers
            and (result is before or result.is_error)
        ):
            raise ConnectionTroubleError(
                f"System 1's reply to {ref} ended without an answer: {result!r}"
            )
        if session.result is not None:
            self._trouble = False
            self._handover.watch(session.result.context_tokens)

    def _said(self, chunks: list[str], exchange: Exchange):
        said = "".join(chunk for chunk in chunks if NOTHING not in chunk)
        if said and said.strip():
            line = RENDERER.render([SignalLine(tag="Said aloud", label=None, text=said)])
            at = None
            if exchange not in self._deferred:
                at = len(self._handover.lines)
                self._handover.lines.append(line)
            exchange.said.append(line)
            self._last_said = (exchange, len(exchange.said) - 1, at, line)

    def _flush_early(self, early: EarlyReply):
        """Adds the early reply's recorded `[Said aloud]` lines to the handover lines."""
        self._deferred.discard(early.exchange)
        self._handover.lines.extend(early.exchange.said)

    def _hold(self, exchange: Exchange, said: int, lines: int):
        """Holds a cut query's `[Said aloud]` line open until its heard text arrives."""
        exchange.hold()
        if len(exchange.said) > said:
            index = len(exchange.said) - 1
            at = len(self._handover.lines) - 1 if len(self._handover.lines) > lines else None
            self._heard.append((exchange, index, at, exchange.said[index]))
        else:
            self._heard.append((exchange, None, None, None))

    def _absorb(self, thoughts: list[Thought]):
        """Publishes `absorbed` for each of `thoughts`."""
        for thought in thoughts:
            self._bus.publish(
                ThoughtResolved(ts=time.time(), thought_id=thought.thought_id, fate="absorbed")
            )

    def _put_back(self, thoughts: list[Thought]):
        """Returns `thoughts` to the thought queue."""
        if thoughts and self._thoughts is not None:
            self._thoughts.put_back(thoughts)

    def _adopts(self, conversation_id: str, speech_end_ts: float | None) -> bool:
        early = self._early
        if early is None:
            logger.info("Early reply absent")
            return False
        if early.adopted:
            return True
        tolerance_s = self._config.early_tolerance_ms / 1000.0
        covered = speech_end_ts is not None and early.audio_end_ts >= speech_end_ts - tolerance_s
        if early.conversation_id in (None, conversation_id) and covered:
            logger.info("Early reply adopted")
            early.adopted = True
            return True
        logger.info(
            "Early reply dropped: covers {:.2f}, speech ended {:.2f}",
            early.audio_end_ts,
            0.0 if speech_end_ts is None else speech_end_ts,
        )
        self.withdraw()
        return False

    def _drop_queued(self):
        early = self._adopted
        if early is None:
            return
        kept = []
        while not early.queue.empty():
            item = early.queue.get_nowait()
            if not isinstance(item, AnswerUnit):
                kept.append(item)
        for item in kept:
            early.queue.put_nowait(item)

    def _prompt_ids(self) -> list[str]:
        return [] if self._prompt is None else self._prompt.injected_ids

    def _held(self) -> set[str]:
        if self._prompt is None:
            return set()
        return set(self._prompt.injected_ids) | self._prompt.recalled

    async def _summarise(
        self, summary: str | None, aged: list[str], job_id: str
    ) -> str | None:
        return await self._summarizer.summarize(summary, aged, job_id)

    async def _warm(self):
        """Sends one minimal query so the system prompt is cached before the first turn."""
        session = self._handover.session
        if session is None:
            return
        try:
            async for _ in session.stream(WARM, EMPTY):
                pass
        except Exception as error:
            logger.warning("Responder warm-up failed: {}", error)
            return
        result = session.result
        if result is not None:
            logger.info("Responder warm-up cost ${:.4f}", result.cost_usd)

    async def _prime(self, session: ResponderSession):
        async for _ in session.stream(PRIME, EMPTY):
            pass

    async def _install(
        self, session: ResponderSession, prompt: SessionPrompt, caught_up: list[str]
    ):
        self._prompt = prompt
        self._catch_up = caught_up

    async def _connected(self) -> ResponderSession:
        if self._handover.session is None:
            await self._open()
        session = self._handover.session
        if session is None:
            raise ConnectionTroubleError("Responder session is closed")
        return session

    async def _drop(self, session: ResponderSession):
        if self._handover.session is session:
            self._handover.detach()
        try:
            await session.close()
        except Exception:
            logger.exception("Responder session close after a usage limit failed")

    async def _rotate(self, subscription: Subscription):
        async for _ in subscription:
            async with self._lock:
                session = self._handover.session
                self._handover.clear()
                self._catch_up = []
                self._origin = (None, None)
                try:
                    if session is not None:
                        await session.close()
                    await self._open()
                except UsagePausedError:
                    logger.info("Responder session stays closed after rotation: usage paused")
                except Exception as error:
                    if connection_trouble(error):
                        logger.warning("Responder rotation failed: {}", error)
                    else:
                        logger.exception("Responder session rotation failed")

    async def _open(self):
        async with self._opening:
            if self._handover.session is None:
                session, job_id, prompt = await self._connect(
                    self._handover.summary, self._handover.carried()
                )
                self._handover.attach(session, job_id)
                self._prompt = prompt

    async def _connect(
        self, summary: str | None, carried: list[str]
    ) -> tuple[ResponderSession, str, SessionPrompt]:
        job_id = new_id("responder")
        prompt = await self._context.session_prompt(job_id, summary, carried)
        session = ResponderSession(
            self._gateway,
            self._tools,
            self._config,
            self._read_roots,
            self._deny,
            self._settings,
            self._cwd,
            job_id,
        )
        await session.open(prompt)
        return session, job_id, prompt


def _shown(context: str) -> list[str]:
    """Returns the lines of a turn context that System 2 reads, one entry per paradigm line."""
    return [line for line in ENTRY.split(context) if line and not line.startswith(OWN_LINES)]
