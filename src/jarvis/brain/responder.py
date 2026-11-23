import asyncio
import json
import re
import time
from collections import deque
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any

from loguru import logger

from jarvis.brain.context_assembler import ContextAssembler
from jarvis.brain.conversation_summarizer import ConversationSummarizer
from jarvis.brain.exchange import Exchange
from jarvis.brain.hearing_notes import HearingNotes
from jarvis.brain.jarvis_tools import JarvisTools
from jarvis.brain.piece import Piece
from jarvis.brain.reply import YIELDED, Reply, words
from jarvis.brain.responder_session import ResponderSession
from jarvis.brain.said_line import SaidLine
from jarvis.brain.session_prompt import SessionPrompt
from jarvis.brain.turn_context import TurnContext
from jarvis.bus import EventBus
from jarvis.bus.subscription import Subscription
from jarvis.config.responder_config import ResponderConfig
from jarvis.contracts import (
    AnswerUnit,
    ClauseSpeakerPort,
    ConversationEnded,
    ConversationStarted,
    HandoverState,
    Heard,
    HumourType,
    Injection,
    InjectionKind,
    MindActivity,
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
    from jarvis.turns.riders import Rider, Riders
    from jarvis.turns.speaker_runs import SpeakerRuns

RENDERER = SignalRenderer()
PRIME = "This session continues the conversation above. Reply with the single word: ready."
WARM = "Reply with the single word: ready."
EMPTY = TurnContext(text="", injected_ids=[])
END = object()
JARVIS_TOOLS = "mcp__jarvis__"
ENTRY = re.compile(r"\n(?=\[[A-Z])")
OWN_LINES = ("[Said aloud]", "[Style]", "[Second thought]", "[Background thought]")
SHOWN_INJECTIONS = ("task", "heartbeat", "intention", "question", "status")
LISTENING = RENDERER.render(
    [
        SignalLine(
            tag="Listening",
            label=None,
            text="You were still listening; what you were about to say stayed in your mind, "
            "unspoken.",
        )
    ]
)
HELD_LABELS: dict[str, str] = {
    "task": "finished work",
    "session": "session message",
    "second_thought": "second thought",
}
HEARD_NOTHING = RENDERER.render([SignalLine(tag="Said aloud", label=None, text="(nothing)")])
SENT_KEPT = 32


class Responder:
    """System 1, the quick self: answers every turn and injection, one session per conversation.

    System 1 hears each turn as paradigm lines: the `[Context]` lines of who spoke and who is
    present, then one speech line per speaker's run, read from `speakers.with_held` for a turn
    whose runs it built or joined with the speech held before it, and the owner's words for every
    other voice turn. It answers `<|nothing|>` for
    speech meant for someone else, calls a tool when the turn needs an action, and answers with
    speech for every other turn. `mind()` and `inject()` stream the reply as complete answer
    sentences, spoken as written. Each exchange joins the conversation's lines and the catch-up
    lines as speech, injection and `[Said aloud]` lines, so System 1 reads it at the start of its
    next prompt; a `<|nothing|>` answer joins as nothing. The `[Hearing]` line of `hearing` joins
    the context of every voice turn, and the turn context carries the queued thoughts of
    `ThoughtPort`. A turn's query also carries the items of `riders`, their lines first: results
    and notices that arrived while the person spoke. A query's thoughts and riders reach
    `absorbed` when it yields its first sentence or ends without error, and return when it fails
    first, so each line enters the session once; a piece appended to a running generation carries
    speech only.

    `listen()` sends the words heard since the previous pause to System 1 as one piece and
    returns a future that resolves with the `Reply` that carries it. A piece goes to the running
    generation through the session's `append` while one of its tool calls runs, interrupts a
    generation that still writes and opens a new query, and opens a new query when none runs.
    Each reply to pieces is `listening`: its answer sentences wait in its queue, its `ready` and
    `outcome` describe its latest piece, and the units waiting when a piece is sent are superseded.
    A tool call System 1 makes in a `listening`
    reply runs at once, and `on_act` names the turn it answers. `mind()` releases the listening
    reply of the committed turn's utterance: its queued sentences stream, then the rest as they
    arrive. `yield_floor()` returns a released reply to `listening` and supersedes its waiting
    sentences. The next message System 1 reads opens with a `[Listening]` line after units with
    speech were superseded, a piece interrupted a generation, or a released reply was cut.
    `inject()` sends signal lines that carry no speech: a finished task, a heartbeat or a second
    thought. `streamed(injection)` reads whether the query of `inject(injection)` reached the
    session, and `held()` opens the next query with a `[Context]` line that the reply to an
    injection stayed unheard because the person started speaking before it played. A second
    thought's exchange carries its `[Context]` lines, so System 2 reads where a cut stopped the
    speech. Each generation is one `Reply`, and each `[Said aloud]` line a cut or `heard_last()`
    corrects is one `SaidLine`. `steer()` interrupts the running released reply, drains it to its
    aborted result and sends its injection as the next query; the reply to it streams on the
    running `mind()` or `inject()` iterator, and the interrupted query's remaining sentences are
    dropped. `heard()` sets the `[Said aloud]` text of each cut query to the words the room heard,
    and the exchange publishes once the generation ended and every cut query has that text.
    `heard_last()` sets the `[Said aloud]` text of the latest finished query to the words that
    played, and removes the line when no words played. `generating` is true while System 1 writes
    a `live` reply: a released reply, a turn's reply or an injection's reply. Each change of "a
    generation runs" or "a tool call runs" publishes `MindActivity`.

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
    starts a fresh set. The turn context carries the `[Said aloud]` lines the session lacks, and
    the session prompt's `said` records each one it carried, so a spoken line enters a session
    once. A reply that ends without answer text, as an error or without a result,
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
        riders: "Riders | None" = None,
    ):
        self._speakers = speakers
        self._thoughts = thoughts
        self._riders = riders
        self._sent: deque[Injection] = deque(maxlen=SENT_KEPT)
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
        self._generation: Reply | None = None
        self._draining: Reply | None = None
        self._pieces: list[Piece] = []
        self._sender: asyncio.Task[None] | None = None
        self._due = False
        self._fact: str | None = None
        self._carry: list[str] = []
        self._conversation_id: str | None = None
        self._activity = (False, False)
        self._running: Reply | None = None
        self._unheard: deque[SaidLine] = deque()
        self._last_said: SaidLine | None = None
        self._trouble = False
        self._line_index = 0
        self._bus = bus
        self._cwd = cwd
        self._owner = owner
        self._lock = asyncio.Lock()
        self._opening = asyncio.Lock()
        self._origin: tuple[str | None, str | None] = (None, None)
        self._answering: str | None = None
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
        running = self._running
        return running is not None and running.generating and running.state == "live"

    @property
    def connection_trouble(self) -> bool:
        """Returns whether the latest query ended in a spoken connection line."""
        return self._trouble

    @property
    def origin(self) -> tuple[str | None, str | None]:
        """Returns the conversation id and turn id of the latest answered turn.

        A turn an act of a listening reply names answers in the open conversation.
        """
        conversation_id, turn_id = self._origin
        return (conversation_id or self._conversation_id, turn_id)

    @property
    def answering(self) -> str | None:
        """Returns the owner turn the running query answers.

        A query whose every line comes from the owner's turn names it; a query that carries
        riders or a steer, and an injection query, answer None.
        """
        return self._answering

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
        self._subscription = self._bus.subscribe(ConversationEnded, ConversationStarted)
        self._rotation = asyncio.create_task(self._rotate(self._subscription))
        return phase

    async def close(self):
        """Stops rotating and handing over, then closes the session.

        Each step runs for the parts that started.
        """
        if self._sender is not None:
            self._sender.cancel()
        generation = self._generation
        if generation is not None and generation.task is not None:
            await self._cut(generation)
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

    def resume_turn(self, turn_id: str):
        """Sets the answered turn of the open conversation to `turn_id`."""
        self._origin = (self._origin[0], turn_id)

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
        if self._running is None:
            return
        call = f"{name}({json.dumps(args, ensure_ascii=False)}) -> {' '.join(result.split())}"
        self._running.exchange.actions.append(
            RENDERER.render([SignalLine(tag="Action", label=None, text=call)])
        )

    def listen(
        self,
        heard: Heard,
        utterance_id: str,
        audio_end_ts: float,
        on_act: Callable[[], str | None],
    ) -> "asyncio.Future[Reply]":
        """Queues the piece `heard`, the words said since the previous piece, and returns its reply.

        `heard` covers the audio up to `audio_end_ts` of the utterance `utterance_id`. The
        returned future resolves with the `Reply` that carries the piece once it is sent; pieces
        queued before a send go together. `on_act` runs when a tool call starts in the reply and
        returns the id of the turn the call answers, or None.
        """
        future: asyncio.Future[Reply] = asyncio.get_running_loop().create_future()
        future.add_done_callback(lambda done: done.cancelled() or done.exception())
        self._pieces.append(Piece(heard, utterance_id, audio_end_ts, on_act, future))
        if self._sender is None or self._sender.done():
            self._sender = asyncio.create_task(self._send())
        return future

    async def yield_floor(self, played: str = ""):
        """Returns a released listening reply to `listening`; any other reply is interrupted.

        The released reply's waiting sentences are superseded and its generation runs on.
        `played` holds the words the room heard of the reply; the next message states them as
        its `[Said aloud]` fact.
        """
        generation = self._generation
        if generation is None or not generation.listened:
            await self.interrupt(played)
            return
        if generation.state == "listening":
            return
        logger.info("Reply yielded the floor")
        self._due = True
        self._played(generation, played)
        if generation.closed:
            self._generation = None
            return
        generation.supersede()
        if generation.consuming:
            generation.queue.put_nowait(YIELDED)
        generation.state = "listening"
        generation.settled = False
        generation.released.clear()

    async def mind(
        self, turn: TurnRecord, speech_end_ts: float | None = None
    ) -> AsyncIterator[AnswerUnit]:
        """Streams System 1's reply to `turn` as complete sentences.

        `speech_end_ts` is the time the owner's speech ended, or None for a typed turn and a turn
        joined with held speech. A voice turn with `speech_end_ts` whose utterance is the one
        the listening reply carries releases that reply: its waiting sentences stream, then the
        rest as they arrive. Every other turn runs its own query.
        """
        generation = self._generation
        if not self._releases(generation, turn, speech_end_ts):
            async for unit in self._exchange(turn):
                yield unit
            return
        assert generation is not None
        logger.info("Listening reply released")
        generation.state = "live"
        generation.settled = False
        self._draining = generation
        self._origin = (turn.conversation_id, turn.turn_id)
        self._answering = None if generation.carried_riders else turn.turn_id
        generation.exchange.bind(turn.conversation_id, turn.utterance_id)
        generation.consuming = True
        ended = False
        try:
            while True:
                item = await generation.queue.get()
                if item is END:
                    generation.queue.put_nowait(END)
                    ended = True
                    break
                if item is YIELDED:
                    break
                if isinstance(item, BaseException):
                    raise item
                generation.released.append(item.text)
                yield item
        finally:
            self._draining = None
            generation.consuming = False
            generation.forget_yield()
            if ended:
                self._say_released(generation)
            if ended or generation.state == "live":
                generation.settled = True
                self._settle(generation)

    def _releases(self, generation: Reply | None, turn: TurnRecord, speech_end_ts: float | None):
        return (
            speech_end_ts is not None
            and generation is not None
            and generation.state == "listening"
            and generation.utterance_id == turn.utterance_id
            and generation.conversation_id in (None, turn.conversation_id)
        )

    async def inject(
        self, injection: Injection, conversation_id: str
    ) -> AsyncIterator[AnswerUnit]:
        """Streams System 1's reply to `injection` in `conversation_id`, signal lines only.

        The queued thoughts of the conversation join the query as context. A `<|nothing|>`
        reply yields nothing and joins the conversation's lines as nothing. A usage pause yields
        the refusal line and a connection failure `connection_line()`.
        """
        await self._clear_generation()
        if self._origin[0] != conversation_id:
            self._origin = (conversation_id, None)
        async with self._lock:
            self._answering = None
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
            self._catch_up = [line for line in self._catch_up if line not in injection.lines]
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
            reply = Reply(exchange, conversation_id, "live")
            self._sent.append(injection)
            try:
                stream = self._stream(
                    session, "\n".join(injection.lines), context, injection.source_ref, reply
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
        running = self._running
        if running is None or not self.generating:
            return False
        running.steers.append(injection)
        if self._draining is not None:
            self._draining.drop_units()
        if running.listened:
            said, lines = len(running.exchange.said), len(self._handover.lines)
            self._say_released(running)
            running.released.clear()
            self._hold(running, said, lines)
        session = self._handover.session
        if session is not None:
            await session.interrupt()
        return True

    def heard(self, text: str):
        """Sets the `[Said aloud]` text of the query the latest steer cut to `text`."""
        if not self._unheard:
            return
        said = self._unheard.popleft()
        said.set_heard(text, self._handover.lines)
        said.exchange.release()

    def heard_last(self, text: str):
        """Sets the `[Said aloud]` text of the latest finished query to the words that played.

        Removes the line when `text` has no words.
        """
        if self._last_said is None:
            return
        self._last_said.set_heard(text, self._handover.lines)
        self._last_said = None

    async def interrupt(self, played: str | None = None):
        """Interrupts the running reply of System 1, dropping pending steers, and drains it.

        `played`, when given, holds the words the room heard of a released listening reply.
        """
        running = self._running
        if running is not None:
            running.cut = True
            running.steers.clear()
            if running.listened:
                self._due = True
        generation = self._generation
        if played is not None and generation is not None and generation.state == "live":
            if generation.listened:
                self._due = True
                self._played(generation, played)
        session = self._handover.session
        if session is not None:
            await session.interrupt()

    def streamed(self, injection: Injection) -> bool:
        """Returns whether the query of `inject(injection)` reached System 1's session."""
        return any(sent is injection for sent in self._sent)

    def held(self, source_ref: str, kind: InjectionKind) -> Injection:
        """Opens the next query with a line that the reply to `source_ref` stayed unheard.

        Returns the injection that carries that line alone; `inject` of it takes the line out of
        the pending catch-up lines, so the query holds it once.
        """
        label = HELD_LABELS.get(kind, "message")
        line = RENDERER.render(
            [
                SignalLine(
                    tag="Context",
                    label=None,
                    text=f"Your reply to the {label} stayed unheard; the person started "
                    "speaking before it played.",
                )
            ]
        )
        self._catch_up.append(line)
        logger.info("Reply to {} held unheard", source_ref)
        return Injection(kind=kind, lines=[line], source_ref=source_ref)

    async def _send(self):
        """Sends the queued pieces, those queued before a send together, until none wait."""
        while self._pieces:
            batch, self._pieces = self._pieces, []
            try:
                reply = await self._deliver(batch)
            except Exception as error:
                logger.exception("Sending the heard words to System 1 failed")
                for piece in batch:
                    piece.future.set_exception(error)
            else:
                for piece in batch:
                    piece.future.set_result(reply)

    async def _deliver(self, batch: list[Piece]) -> Reply:
        """Sends `batch` to the running generation or to a new query; returns the reply."""
        heard = Heard(runs=[run for piece in batch for run in piece.heard.runs])
        generation = self._generation
        if (
            generation is not None
            and generation.state == "listening"
            and generation.task is not None
            and not generation.task.done()
        ):
            session = self._handover.session
            if session is not None and session.tool_running:
                try:
                    await self._append(generation, heard, batch[-1])
                except RuntimeError:
                    logger.info("The generation ended before the piece could join it")
                else:
                    return generation
            else:
                logger.info("Piece interrupts the generation that still writes")
                await self._cut(generation)
                self._due = True
        if generation is not None and generation.state == "listening":
            self._supersede(generation)
        return self._start_generation(heard, batch)

    async def _append(self, generation: Reply, heard: Heard, piece: Piece):
        """Appends the words `heard` to the generation's query in flight."""
        session = self._handover.session
        assert session is not None
        turn = TurnRecord.model_construct(channel="voice", text=words(heard))
        present = [] if self._speakers is None else self._speakers.present()
        lines = self._context.speakers(turn, heard, present)
        speech = self._context.speech(turn, heard)
        due, catch_up = self._due, self._catch_up
        if generation.supersede():
            self._due = True
        text = self._framed("\n".join([*lines, *speech]))
        try:
            await session.append(text)
        except RuntimeError:
            self._due, self._catch_up = due, catch_up
            raise
        generation.piece(piece.utterance_id, piece.audio_end_ts)
        generation.on_act = piece.on_act
        generation.carried_riders = False
        generation.exchange.context.extend([*lines, *speech])
        self._handover.lines.extend(speech)
        logger.info("Piece appended to the running generation")
        self._signal()

    def _start_generation(self, heard: Heard, batch: list[Piece]) -> Reply:
        """Starts a listening reply on the words `heard` and returns it."""
        last = batch[-1]
        conversation_id = self._origin[0] or self._conversation_id
        generation = Reply(
            Exchange(self._bus, always=False),
            conversation_id,
            "listening",
            last.utterance_id,
            last.audio_end_ts,
        )
        generation.on_act = last.on_act
        if conversation_id is not None:
            generation.exchange.bind(conversation_id, last.utterance_id)
        generation.exchange.context, self._carry = self._carry, []
        generation.task = asyncio.create_task(self._listen_run(generation, heard))
        self._generation = generation
        logger.info("Listening reply started, covers audio to {:.2f}", last.audio_end_ts)
        return generation

    async def _listen_run(self, generation: Reply, heard: Heard):
        """Runs the listening reply under the lock, queueing its events and then the end marker."""
        session: ResponderSession | None = None
        try:
            async with self._lock:
                if generation.abandoned:
                    return
                session = await self._connected()
                text_words = words(heard)
                turn = TurnRecord.model_construct(channel="voice", text=text_words)
                present = [] if self._speakers is None else self._speakers.present()
                lines = self._context.speakers(turn, heard, present)
                speech = self._context.speech(turn, heard)
                context = await self._context.for_turn(
                    generation.conversation_id or "",
                    text_words,
                    "voice",
                    time.time(),
                    self._held(),
                    self._prompt,
                    self._fact is None,
                )
                generation.thoughts = context.thoughts
                generation.riders = self._take_riders()
                if generation.abandoned:
                    self._put_back(generation.thoughts)
                    self._put_back_riders(generation.riders)
                    generation.thoughts, generation.riders = [], []
                    return
                carried = _rider_lines(generation.riders)
                generation.carried_riders = bool(generation.riders)
                generation.exchange.context.extend(
                    [*carried, *lines, *speech, *_shown(context.text)]
                )
                if self._prompt is not None:
                    self._prompt.recalled.update(context.injected_ids)
                    self._prompt.said.update(context.said_ids)
                self._injected = list(
                    dict.fromkeys(
                        self._prompt_ids() + _rider_refs(generation.riders) + context.injected_ids
                    )
                )
                generation.streaming = True
                at = len(self._handover.lines)
                self._handover.lines.extend(speech)
                thoughts, riders = generation.thoughts, generation.riders
                stream = self._stream(
                    session,
                    "\n".join([*carried, *lines, *speech]),
                    context,
                    generation.utterance_id or "listening",
                    generation,
                    record=False,
                )
                first = True
                async for item in stream:
                    if first and isinstance(item, AnswerUnit):
                        first = False
                        logger.info(
                            "Listening reply first text after {:.2f} s",
                            time.monotonic() - generation.started_ts,
                        )
                    if not generation.reached:
                        generation.reached = True
                        self._reached(thoughts, riders, at, carried)
                    generation.queue.put_nowait(item)
                    generation.mark_ready("nothing" if NOTHING in item.text else "words")
                if not generation.reached:
                    generation.reached = True
                    self._reached(thoughts, riders, at, carried)
        except (UsagePausedError, ConnectionTroubleError) as error:
            logger.warning("Listening reply failed (role responder): {}", error)
            self._return_unreached(generation)
            generation.queue.put_nowait(error)
            if session is not None:
                await self._drop(session)
        except Exception as error:
            logger.exception("Listening reply failed")
            self._return_unreached(generation)
            generation.queue.put_nowait(error)
        finally:
            generation.queue.put_nowait(END)
            generation.mark_ready("ended")
            generation.finished = True
            self._settle(generation)

    def _return_unreached(self, generation: Reply):
        """Puts back the thoughts and riders of a query that ended before its first event."""
        if generation.reached:
            return
        self._put_back(generation.thoughts)
        self._put_back_riders(generation.riders)
        generation.thoughts, generation.riders = [], []

    async def _cut(self, generation: Reply):
        """Interrupts the generation's query and waits for its run to end."""
        generation.cut = True
        generation.steers.clear()
        task = generation.task
        if task is not None and not task.done():
            if generation.streaming:
                session = self._handover.session
                if session is not None:
                    await session.interrupt()
            else:
                generation.abandoned = True
                task.cancel()
        if task is not None:
            await asyncio.gather(task, return_exceptions=True)

    def _supersede(self, generation: Reply):
        """Drops the sentences waiting in `generation` and settles it."""
        if generation.supersede():
            self._due = True
        generation.settled = True
        self._settle(generation)
        if self._generation is generation:
            self._generation = None

    async def _clear_generation(self):
        """Cuts and supersedes the listening reply before a query of another kind."""
        generation = self._generation
        if generation is None or generation.state != "listening":
            return
        if generation.task is not None and not generation.task.done():
            await self._cut(generation)
            self._due = True
        self._supersede(generation)

    def _settle(self, generation: Reply):
        """Ends the exchange of `generation` once its run ended and its units were settled."""
        if generation.closed or not (generation.finished and generation.settled):
            return
        generation.closed = True
        generation.exchange.end()
        if not generation.exchange.published and generation.listened:
            self._carry.extend(generation.exchange.context)

    def _say_released(self, generation: Reply):
        """Adds the `[Said aloud]` line of the units a release yielded."""
        self._say(generation, "".join(t for t in generation.released if NOTHING not in t))

    def _say(self, generation: Reply, said: str):
        if not said.strip():
            return
        exchange = generation.exchange
        line = RENDERER.render([SignalLine(tag="Said aloud", label=None, text=said)])
        at = len(self._handover.lines)
        self._handover.lines.append(line)
        exchange.said.append(line)
        self._last_said = SaidLine(exchange, len(exchange.said) - 1, at, line)

    def _played(self, generation: Reply, played: str):
        """Sets the `[Said aloud]` line of the released reply to the words that played.

        The line also becomes the fact the next message states after `[Listening]`.
        """
        last = self._last_said
        if last is not None and last.exchange is generation.exchange:
            last.set_heard(played, self._handover.lines)
        else:
            self._say(generation, played)
        self._last_said = None
        self._fact = (
            RENDERER.render([SignalLine(tag="Said aloud", label=None, text=played)])
            if played.strip()
            else None
        )

    def _framed(self, text: str) -> str:
        """Returns `text` with the `[Listening]` line due and the catch-up lines before it."""
        if self._due:
            text = f"{LISTENING}\n{self._fact or HEARD_NOTHING}\n{text}"
            self._fact = None
            self._due = False
        if self._catch_up:
            text = "Before this message, the conversation went on:\n{}\n\n{}".format(
                "\n".join(self._catch_up), text
            )
            self._catch_up = []
        return text

    def _signal(self):
        """Publishes `MindActivity` when a generation or a tool call starts or ends."""
        running = self._running
        session = self._handover.session
        state = (
            running is not None and running.generating,
            session is not None and session.tool_running,
        )
        if state != self._activity:
            self._activity = state
            self._bus.publish(MindActivity(ts=time.time(), generating=state[0], tool=state[1]))

    async def _exchange(self, turn: TurnRecord) -> AsyncIterator[AnswerUnit]:
        await self._clear_generation()
        async with self._lock:
            session = await self._connected()
            self._origin = (turn.conversation_id, turn.turn_id)
            heard = None if self._speakers is None else self._speakers.with_held(turn.utterance_id)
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
                self._prompt,
                self._fact is None,
            )
            context = self._hearing.annotate(context, turn.utterance_id)
            if self._prompt is not None:
                self._prompt.recalled.update(context.injected_ids)
                self._prompt.said.update(context.said_ids)
            riders = self._take_riders()
            self._answering = None if riders else turn.turn_id
            carried = _rider_lines(riders)
            text = "\n".join([*carried, text])
            self._injected = list(
                dict.fromkeys(self._prompt_ids() + _rider_refs(riders) + context.injected_ids)
            )
            at = len(self._handover.lines)
            self._handover.lines.extend(speech)
            exchange = Exchange(self._bus, always=True)
            exchange.context = [*carried, *lines, *speech, *_shown(context.text)]
            exchange.bind(turn.conversation_id, turn.turn_id)
            reply = Reply(exchange, turn.conversation_id, "live")
            stream = self._stream(session, text, context, turn.turn_id, reply)
            thoughts, absorbed, spoken = context.thoughts, False, False
            try:
                async for item in stream:
                    if not absorbed:
                        self._reached(thoughts, riders, at, carried)
                        absorbed = True
                    spoken = True
                    yield item
                if not absorbed:
                    self._reached(thoughts, riders, at, carried)
            except UsagePausedError:
                if not absorbed:
                    self._put_back(thoughts)
                    self._put_back_riders(riders)
                await self._drop(session)
                if not spoken:
                    raise
            except ConnectionTroubleError as error:
                if not absorbed:
                    self._put_back(thoughts)
                    self._put_back_riders(riders)
                logger.warning("Responder query failed (role responder): {}", error)
                await self._drop(session)
                raise
            except BaseException:
                if not absorbed:
                    self._put_back(thoughts)
                    self._put_back_riders(riders)
                raise

    async def _stream(
        self,
        session: ResponderSession,
        text: str,
        context: TurnContext,
        ref: str,
        reply: Reply,
        record: bool = True,
    ) -> AsyncIterator[AnswerUnit]:
        """Streams the query `text` of `reply`, then the query of each steer that cut it.

        With `record` true the run adds its `[Said aloud]` lines to the reply's exchange, holds
        a cut query's line until `heard()` fills it, and ends the exchange; a run with `record`
        false leaves those to its consumer.
        """
        exchange = reply.exchange
        self._running = reply
        reply.generating = True
        self._signal()
        try:
            while True:
                said, lines_before = len(exchange.said), len(self._handover.lines)
                async for unit in self._query(session, text, context, ref, reply, record):
                    yield unit
                if not reply.steers:
                    break
                if record:
                    self._hold(reply, said, lines_before)
                steered, reply.steers = reply.steers, []
                self._answering = None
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
            reply.generating = False
            reply.steers.clear()
            if self._running is reply:
                self._running = None
            self._signal()
            if record:
                exchange.end()

    async def _query(
        self,
        session: ResponderSession,
        text: str,
        context: TurnContext,
        ref: str,
        reply: Reply,
        record: bool,
    ) -> AsyncIterator[AnswerUnit]:
        text = self._framed(text)
        chunks: list[str] = []
        reply.cut = False
        before = session.result
        try:
            async for unit in session.stream(text, context):
                chunks.append(unit.text)
                yield unit
        finally:
            if record:
                self._said(chunks, reply)
        answer = "".join(chunks)
        result = session.result
        if (
            not answer.strip()
            and not reply.cut
            and not reply.steers
            and (result is before or result.is_error)
        ):
            raise ConnectionTroubleError(
                f"System 1's reply to {ref} ended without an answer: {result!r}"
            )
        if session.result is not None:
            self._trouble = False
            self._handover.watch(session.result.context_tokens)

    def _said(self, chunks: list[str], reply: Reply):
        said = "".join(chunk for chunk in chunks if NOTHING not in chunk)
        if said and said.strip():
            exchange = reply.exchange
            line = RENDERER.render([SignalLine(tag="Said aloud", label=None, text=said)])
            at = None
            if not reply.deferred:
                at = len(self._handover.lines)
                self._handover.lines.append(line)
            exchange.said.append(line)
            self._last_said = SaidLine(exchange, len(exchange.said) - 1, at, line)

    def _hold(self, reply: Reply, said: int, lines: int):
        """Holds a cut query's `[Said aloud]` line open until its heard text arrives."""
        exchange = reply.exchange
        exchange.hold()
        if len(exchange.said) > said:
            index = len(exchange.said) - 1
            at = len(self._handover.lines) - 1 if len(self._handover.lines) > lines else None
            self._unheard.append(SaidLine(exchange, index, at, exchange.said[index]))
        else:
            self._unheard.append(SaidLine(exchange, None, None, None))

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

    def _reached(self, thoughts: list[Thought], riders: list["Rider"], at: int, carried: list[str]):
        """Settles the thoughts and riders of a query that reached the session.

        The carried rider lines join the handover lines at `at`, ahead of the turn's speech.
        """
        self._absorb(thoughts)
        self._absorb_riders(riders)
        self._handover.lines[at:at] = carried

    def _take_riders(self) -> list["Rider"]:
        """Takes the items that ride with this query."""
        return [] if self._riders is None else self._riders.take()

    def _absorb_riders(self, riders: list["Rider"]):
        """Settles `riders` as delivered."""
        if riders and self._riders is not None:
            self._riders.absorbed(riders)

    def _put_back_riders(self, riders: list["Rider"]):
        """Offers `riders` for the next query again."""
        if riders and self._riders is not None:
            self._riders.put_back(riders)

    def _tool_started(self, name: str):
        """Marks the listening reply ready at a tool call and names the turn the call answers."""
        generation = self._running
        if (
            generation is not None
            and generation.state == "listening"
            and name.startswith(JARVIS_TOOLS)
        ):
            generation.mark_ready("tool")
            turn_id = None if generation.on_act is None else generation.on_act()
            if turn_id is not None:
                self._origin = (self._origin[0], turn_id)
                self._answering = None if generation.carried_riders else turn_id
        self._signal()

    def _tool_done(self):
        self._signal()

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
        async for event in subscription:
            if isinstance(event, ConversationStarted):
                self._conversation_id = event.conversation_id
                continue
            self._conversation_id = None
            async with self._lock:
                session = self._handover.session
                self._handover.clear()
                self._catch_up = []
                self._origin = (None, None)
                self._answering = None
                self._generation = None
                self._carry = []
                self._due = False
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
            self._tool_started,
            self._tool_done,
        )
        await session.open(prompt)
        return session, job_id, prompt


def _rider_lines(riders: list["Rider"]) -> list[str]:
    """Returns the injection lines of `riders`, oldest first."""
    return [line for rider in riders for line in rider.injection.lines]


def _rider_refs(riders: list["Rider"]) -> list[str]:
    """Returns the thought ids of the second thoughts among `riders`."""
    return [
        rider.injection.source_ref
        for rider in riders
        if rider.injection.kind == "second_thought"
    ]


def _shown(context: str) -> list[str]:
    """Returns the lines of a turn context that System 2 reads, one entry per paradigm line."""
    return [line for line in ENTRY.split(context) if line and not line.startswith(OWN_LINES)]
