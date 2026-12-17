import asyncio
import json
import re
import time
from collections import deque
from collections.abc import AsyncIterator, Awaitable, Callable
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Any

from loguru import logger

from jarvis.audio.sentence_count import count_sentences
from jarvis.brain.context_assembler import ContextAssembler
from jarvis.brain.conversation_summarizer import ConversationSummarizer
from jarvis.brain.exchange import Exchange
from jarvis.brain.hearing_notes import HearingNotes
from jarvis.brain.jarvis_tools import JarvisTools
from jarvis.brain.piece import Piece, batch_heard
from jarvis.brain.reply import Reply, join_heard, words
from jarvis.brain.responder_session import JARVIS_PREFIX, ResponderSession
from jarvis.brain.said_line import SaidLine
from jarvis.brain.session_fork import SessionFork
from jarvis.brain.session_prompt import SessionPrompt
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
    ClauseSpeakerPort,
    ConversationEnded,
    ConversationStarted,
    HandoverState,
    Heard,
    HumourType,
    Injection,
    InjectionKind,
    MindActivity,
    PlaybackChanged,
    PlaybackCut,
    SessionHandedOver,
    SignalLine,
    SpeechStarted,
    SystemPhase,
    ToolAnswered,
    ToolCalled,
    TurnReceived,
    TurnRecord,
)
from jarvis.ids import new_id
from jarvis.personality.owner_name import OwnerName
from jarvis.sdk import ClaudeGateway
from jarvis.sdk.rolling_handover import RollingHandover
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
    from jarvis.turns.riders import Rider, Riders
    from jarvis.turns.speaker_runs import SpeakerRuns

RENDERER = SignalRenderer()
PRIME = "This session continues the conversation above. Reply with the single word: ready."
WARM = "Reply with the single word: ready."
EMPTY = TurnContext(text="")
END = object()
SCHEMA_TOOL = "ToolSearch"
ENTRY = re.compile(r"\n(?=\[[A-Z])")
OWN_LINES = ("[Said aloud]",)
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
HELD_LABELS: dict[str, str] = {"session": "session message", "agent": "agent message"}
SENT_KEPT = 32


class Responder:
    """System 1, the quick self: answers every turn and injection, one session per conversation.

    System 1 hears each turn as paradigm lines: the `[Context]` lines of how the turn reached it,
    then one speech line per run of the owner's words, read from `speakers.with_held` for a turn
    whose runs it built or joined with the speech held before it, and the owner's words for every
    other voice turn. It answers `<|nothing|>` for speech meant for someone else, calls a tool
    when the turn needs an action, and speaks through `speak` calls for every other turn.
    `mind()` and `inject()` stream the reply as complete answer sentences, the `text` of its
    `speak` calls, spoken as written. Each exchange
    joins the conversation's lines and the catch-up lines as speech, injection and `[Said aloud]`
    lines, so System 1 reads it at the start of its next prompt; a `<|nothing|>` answer joins as
    nothing. The `[Hearing]` line of `hearing` joins the context of every voice turn. A turn's
    query also carries the items of `riders`, their lines first: notices that arrived while the
    owner spoke. A query's riders reach `absorbed` when it yields its first sentence or ends
    without error, and return when it fails first, so each line enters the session once.

    `listen()` takes the words heard since the previous pause as one piece and returns a future
    that resolves with the `Reply` that carries it. Every submission is a draft until the turn
    commits: a piece sent at a pause interrupts a draft that still writes and opens a new query,
    or opens a new query when none runs. The new query carries the owner's whole utterance since
    the anchor, the end of the last committed turn; it runs on a fork of the session rewound to
    the anchor, so the session receives the utterance as one message. Each reply to pieces is
    `listening`: its answer sentences wait in its queue, its `ready` and `outcome` describe its
    latest piece, and the units waiting when a piece is sent are superseded.

    A tool call of a `listening` reply other than `speak` and `ToolSearch` waits for the verdict
    of its reply (`Reply.cleared`): the commit lets it run, and a later piece or a cut of the
    reply denies it, a committed reply's included. The first such call marks the reply ready
    with outcome `tool`. `mind()` releases the listening reply of the committed turn's utterance.
    The released reply's queued
    sentences stream, then the rest as they arrive. The next message System 1 reads opens with a
    `[Listening]` line after units with speech were superseded or a piece interrupted a
    generation that stayed in the session.

    System 1's session holds exactly what happened in the world: the owner's words, the actions
    that completed and the speech he heard. Each `speak` call of a reply has a line in the
    `ledger`; `lines_played()` marks the lines a finished utterance played in full. A draft
    that is superseded or stopped drops its lines. `stop(cut)` is the one stop of a committed
    reply, called at a barge-in: it marks the lines the playback `cut` shows as played and
    closes the reply's tool gate, and a task lets the executing tool call finish (up to
    `turns.step_wait_s`), interrupts the reply and rewinds the session to
    `ResponderSession.kept_point`, the end of the last step that completed an action or whose
    speech played in full; later queries wait for the task. The session continues on a fork
    resumed at that point; the speech lines after it leave the ledger, and the reply's
    `[Said aloud]` line holds the words the room heard. A stop whose fork fails to open leaves
    the session as it is and opens the next message with `[Listening]`.

    System 1's session persists its transcript, and a `SpeechStarted` read straight from the bus
    rewinds an unheard reply. While a listening draft has played no audio, running or finished,
    the onset opens a `SessionFork` of the live session rewound to
    the transcript point before that reply's query. A piece that supersedes the reply while its
    fork is open switches the conversation to the fork: the old session closes, and the piece's
    query repeats every message text sent after the reply's anchor, the superseded reply's own
    last, ahead of the piece's speech, with no `[Listening]` line for that reply. A fork that is
    still opening at the piece is discarded and the piece takes the `[Listening]` path; a fork is
    also discarded when its reply is released, when another query clears it. The retired
    session's transcript stays until a query starts on a session whose `point` names its own id,
    so a second rewind finds its anchor in the transcript the first rewind resumed from.

    With a `reflex`, each listening reply's query opens with the reflex's opener for the owner's
    words since the anchor: a `speak` call the session holds ahead of System 1's turn, whose line
    plays first when the turn commits and leaves with the draft when the draft rewinds. Once an
    opener's audio plays, the reflex stays off until that reply ends or is interrupted.

    `inject()` sends signal lines that carry no speech: a finished Claude Code session, an
    agent's report or question, a status line or an intention. `streamed(injection)` reads
    whether the query of `inject(injection)` reached the session, and `held()` opens the next
    query with a `[Context]` line that the reply to an injection stayed unheard because the
    person started speaking before it played. Each generation is one `Reply`, and the latest
    `[Said aloud]` line a release wrote is one
    `SaidLine`. `generating` is true while System 1 writes a `live` reply: a released reply, a
    turn's reply or an injection's reply. Each change of "a generation runs" or "a tool call
    runs" publishes `MindActivity`.

    Each reply publishes `ExchangeRecorded` when System 1's generation ends: the speech and
    context lines the turn carried, one `[Action]` line per tool call with its result, and the
    `[Said aloud]` text. An `inject()` reply publishes it when it said or did something, under the
    injection's `source_ref`. Each tool call of System 1 publishes `ToolCalled` as it is issued and
    `ToolAnswered` when its result returns; a call still open when its query ends is answered as
    `Interrupted`, failed.

    Queries run one at a time under a lock. The session lives until shutdown or the handover,
    and each handover publishes `SessionHandedOver` as its successor takes over.
    `ConversationStarted` and `ConversationEnded` set the conversation id the turns carry. The
    turn context carries the `[Said aloud]` lines the session lacks, and the session prompt's
    `said` records each one it carried, so a spoken line enters a session once. A reply that ends
    without answer text, as an error or without a result, raises `RuntimeError` unless
    `interrupt()` cut it.

    A turn refused while Claude usage is spent raises `UsagePausedError` carrying the gate's
    refusal line. A limit that lands mid-turn ends the turn, raises the line when no text has
    been produced, and discards the session. A query that meets a connection, timeout or API
    failure is logged at WARNING, discards the session and raises `ConnectionTroubleError`; the
    next turn opens a fresh session. `inject()` yields the refusal line or `connection_line()` in
    those cases. `connection_trouble` is true from a spoken connection line until the next
    completed query.

    The context rolls through the session's life. Every exchange adds one line per speaker to the
    session's lines. `RollingHandover` describes the handover at `handover_at` and
    `force_at`: a new session is seeded with the summary and the most recent lines, primed with
    one query, and swapped in under the lock between two replies. The lines exchanged in the old
    session while the handover ran open the first prompt of the new session. The first handover
    ready for the live session swaps in; a handover whose source session has been replaced or
    closed closes the session it opened. A failed handover, an unusable summary among its causes,
    is logged and retried with a doubling backoff; the live session stays. A normal handover runs
    once per session, and a forced one runs again on a later reply at or above `force_at`. A
    session opened after a usage pause carries the summary and the most recent lines. `learn`
    runs as each handover summarises, and starts the reflector.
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
        ledger: SpeechLedger,
        turns: TurnsConfig,
        plugins: list[Path],
        speakers: "SpeakerRuns | None" = None,
        riders: "Riders | None" = None,
        chrome: Callable[[], Awaitable[bool]] | None = None,
        write_roots: list[Path] | None = None,
        learn: Callable[[], object] | None = None,
        reflex: "Reflex | None" = None,
    ):
        self._learn = learn
        self._reflex = reflex
        self._opener_played = False
        self._step_wait_s = turns.step_wait_s
        self._speakers = speakers
        self._riders = riders
        self._plugins = plugins
        self._chrome = chrome
        self._write_roots = write_roots or []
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
        self._ledger = ledger
        self._anchored: tuple[tuple[str, str] | None, list[str]] = (None, [])
        self._carry: list[str] = []
        self._conversation_id: str | None = None
        self._activity = (False, False, 0)
        self._agents = 0
        self._running: Reply | None = None
        self._latest: Reply | None = None
        self._stopping: asyncio.Task[None] | None = None
        self._last_said: SaidLine | None = None
        self._trouble = False
        self._line_index = 0
        self._bus = bus
        self._cwd = cwd
        self._owner = owner
        self._lock = asyncio.Lock()
        self._opening = asyncio.Lock()
        self._fork = SessionFork()
        self._files = SessionFiles(cwd)
        self._closing = False
        self._ended: list[ResponderSession] = []
        self._kept: list[ResponderSession] = []
        self._floor: Subscription | None = None
        self._floor_task: asyncio.Task[None] | None = None
        self._origin: tuple[str | None, str | None] = (None, None)
        self._prompt: SessionPrompt | None = None
        self._resume_point: tuple[str, str] | None = None
        self._resume_seed: tuple[str | None, list[str]] = (None, [])
        self._closed_point: tuple[str, str] | None = None
        self._inherited: str | None = None
        self._subscription: Subscription | None = None
        self._following: asyncio.Task[None] | None = None
        self._catch_up: list[str] = []
        self._handover: RollingHandover[ResponderSession, SessionPrompt] = RollingHandover(
            handover_at=config.handover_at,
            force_at=config.force_at,
            carry_verbatim=config.carry_verbatim,
            summarise=self._summarise,
            open_session=self._connect,
            close=self._end,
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
        """Returns the conversation id and turn id of the latest answered turn."""
        conversation_id, turn_id = self._origin
        return (conversation_id or self._conversation_id, turn_id)

    @property
    def job_id(self) -> str:
        """Returns the job id of the current session, the run id of the notes it saves."""
        return self._handover.job_id or ""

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
        """Opens System 1's session and starts following the conversation id.

        A restored state that holds a transcript point resumes that transcript under a new
        session id, with the summary and carried lines its session opened with, and keeps it
        until the conversation ends; every other transcript of the working folder goes.

        A session refused while usage is spent, or one that meets connection trouble, leaves
        the responder closed; the next turn asks again.

        Returns:
            `ready` once the session is open, `usage_paused` while usage is spent, and `failed`
            after connection trouble.
        """
        self._cwd.mkdir(parents=True, exist_ok=True)
        resume = self._resume_point
        self._files.clear(keep=None if resume is None else resume[0])
        self._inherited = None if resume is None else resume[0]
        phase: SystemPhase = "ready"
        try:
            await self._open()
            if self._config.warm_at_start and resume is None:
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
        self._following = asyncio.create_task(self._follow_conversation(self._subscription))
        self._floor = self._bus.subscribe(SpeechStarted, PlaybackChanged, AgentChanged)
        self._floor_task = asyncio.create_task(self._watch_floor(self._floor))
        return phase

    async def close(self):
        """Stops following the conversation and handing over, then closes the session.

        Each step runs for the parts that started. The live session closes and its transcript
        stays until `delete_transcripts()`; `snapshot()` keeps the closed session's point.
        """
        self._closing = True
        if self._sender is not None:
            self._sender.cancel()
        generation = self._generation
        if generation is not None and generation.task is not None:
            await self._cut(generation)
        await self.stopped()
        session = self._handover.session
        self._closed_point = None if session is None else session.point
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
            await self._fork.close()
            await self._handover.close()

    def delete_transcripts(self):
        """Deletes the transcripts of the sessions `close()` ended."""
        ended, self._ended = self._ended, []
        for session in ended:
            session.delete_transcript()
        self._clear_kept()

    def _clear_kept(self):
        if self._inherited is not None:
            self._files.delete(self._inherited)
            self._inherited = None
        kept, self._kept = self._kept, []
        for session in kept:
            session.delete_transcript()

    def snapshot(self) -> HandoverState:
        """Returns the summary, the lines, the catch-up lines, the transcript point and its seed."""
        session = self._handover.session
        prompt = self._prompt
        return HandoverState(
            summary=self._handover.summary,
            lines=list(self._handover.lines),
            pending=list(self._catch_up),
            point=self._closed_point if session is None else session.point,
            seed_summary=None if prompt is None else prompt.summary,
            seed_lines=[] if prompt is None else list(prompt.carried),
        )

    def restore(self, state: HandoverState, conversation_id: str):
        """Sets the history from `state` and the conversation it belongs to, before `start`."""
        self._handover.restore(state.summary, state.lines)
        self._catch_up = list(state.pending)
        self._origin = (conversation_id, None)
        self._resume_point = state.point
        self._resume_seed = (state.seed_summary, list(state.seed_lines))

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
        if self._running is None or name == SPEAK:
            return
        call = f"{name}({json.dumps(args, ensure_ascii=False)}) -> {' '.join(result.split())}"
        self._running.exchange.actions.append(
            RENDERER.render([SignalLine(tag="Action", label=None, text=call)])
        )

    def listen(
        self, heard: Heard, utterance_id: str, audio_end_ts: float
    ) -> "asyncio.Future[Reply]":
        """Takes the piece `heard`, the words said since the previous piece, and returns its reply.

        `heard` covers the audio up to `audio_end_ts` of the utterance `utterance_id`. The
        returned future resolves with the `Reply` that carries the piece once it is sent; pieces
        waiting for one send go together.
        """
        piece = Piece(heard, utterance_id, audio_end_ts, _future())
        self._pieces.append(piece)
        self._start_sender()
        return piece.future

    async def _opener(self, generation: Reply, previous_line: str | None) -> str | None:
        """Returns the reflex opener for the words `generation` carries, or None.

        The reflex runs on spoken words while no opener has played in the reply that is under way.
        `previous_line` is the assistant's previous line of the conversation, or None.
        """
        if (
            self._reflex is None
            or self._opener_played
            or any(run.typed for run in generation.since.runs)
        ):
            return None
        found = await self._reflex.opener(
            words(generation.since), previous_line, generation.utterance_id or ""
        )
        generation.opened = found is not None
        return None if found is None else found.text

    def _start_sender(self):
        if self._sender is None or self._sender.done():
            self._sender = asyncio.create_task(self._send())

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
        logger.debug(
            "Listening reply released: gen={} utt={} turn={}",
            generation.gen,
            turn.utterance_id,
            turn.turn_id,
        )
        self._fork.discard("the reply plays")
        generation.state = "live"
        generation.decide(True)
        self._publish_tool_events(generation)
        generation.settled = False
        self._draining = generation
        self._origin = (turn.conversation_id, turn.turn_id)
        generation.exchange.bind(turn.conversation_id, turn.utterance_id)
        ended = False
        try:
            while True:
                item = await generation.queue.get()
                if item is END:
                    generation.queue.put_nowait(END)
                    ended = True
                    break
                if isinstance(item, BaseException):
                    raise item
                generation.released.append(item.text)
                yield item
        finally:
            self._draining = None
            if ended:
                self._opener_played = False
                if not generation.cut:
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

        A `<|nothing|>` reply yields nothing and joins the conversation's lines as nothing. A
        usage pause yields the refusal line and a connection failure `connection_line()`.
        """
        await self._clear_generation()
        await self.stopped()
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
            self._catch_up = [line for line in self._catch_up if line not in injection.lines]
            exchange = Exchange(self._bus, always=False)
            exchange.context = list(injection.lines)
            exchange.bind(conversation_id, injection.source_ref)
            self._handover.lines.extend(injection.lines)
            spoken = False
            reply = Reply(exchange, conversation_id, "live")
            self._sent.append(injection)
            try:
                stream = self._stream(
                    session,
                    "\n".join(injection.lines),
                    EMPTY,
                    injection.source_ref,
                    reply,
                )
                async for unit in stream:
                    if NOTHING in unit.text:
                        continue
                    spoken = True
                    yield unit
            except UsagePausedError as paused:
                await self._drop(session)
                if not spoken:
                    yield AnswerUnit(text=str(paused))
            except ConnectionTroubleError as error:
                logger.warning("Responder inject failed (role responder): {}", error)
                await self._drop(session)
                if not spoken:
                    yield AnswerUnit(text=self.connection_line())

    async def stop(self, cut: PlaybackCut | None = None):
        """Stops the running reply at a barge-in and starts the rewind of the session.

        `cut` is where playback stopped, None when nothing played. A draft is cut at once and
        its lines leave the ledger; the next piece rewinds it to its anchor. A committed reply
        that has not reached its stream is cancelled and sends no query. A committed reply that
        streams marks the lines `cut` shows as played and closes its tool gate: every later
        tool call of the reply is denied. The call returns then, and the stop's task finishes
        on its own: it waits for the executing tool call (up to `turns.step_wait_s`),
        interrupts the reply and continues the session on a fork resumed at
        `ResponderSession.kept_point`. The speech lines after that point leave the ledger and
        the reply's `[Said aloud]` line holds the words the room heard. Every query of the
        responder waits for the task (`stopped()`). Without a running reply or unplayed
        speech nothing happens.
        """
        generation = self._generation
        if generation is not None and generation.state == "listening":
            await self._stop_draft(generation)
            return
        if self._stopping is not None and not self._stopping.done():
            return
        if (
            generation is not None
            and generation.task is not None
            and not generation.task.done()
            and not generation.streaming
        ):
            await self._cut(generation)
            return
        reply = self._latest
        session = self._handover.session
        if reply is None or session is None:
            return
        self._played_by(cut)
        if not reply.generating and not any(
            line.status == "queued" for line in self._lines(reply)
        ):
            return
        logger.debug("Reply stops: gen={} generating={}", reply.gen, reply.generating)
        self._opener_played = False
        self._played(reply, "" if cut is None else cut.spoken_prefix)
        reply.cut = True
        self._stopping = asyncio.create_task(self._finish_stop(reply, session))

    async def stopped(self):
        """Waits for the task of the stop in progress."""
        if self._stopping is not None:
            await asyncio.gather(self._stopping, return_exceptions=True)

    async def _finish_stop(self, reply: Reply, session: ResponderSession):
        """Waits for the executing call, interrupts `reply` and rewinds the session."""
        try:
            if reply.generating:
                await session.interrupt_after_step(self._step_wait_s)
            if reply.task is not None:
                await asyncio.gather(reply.task, return_exceptions=True)
            await self._rewind(reply, session)
        except Exception:
            logger.exception("Reply stop failed")

    async def _stop_draft(self, generation: Reply):
        """Cuts the draft at once and drops its lines; its next piece rewinds it."""
        await self._cut(generation)
        self._ledger.drop([line.id for line in self._lines(generation) if line.status == "queued"])
        generation.supersede()

    def _played_by(self, cut: PlaybackCut | None):
        """Marks as played the lines the playback `cut` shows played in full."""
        if cut is None:
            return
        self._ledger.played(cut.played_ids)
        ids = [line.id for line in self._ledger.between(0)]
        if cut.speech_id in ids:
            self._ledger.played(ids[: ids.index(cut.speech_id)])

    async def _rewind(self, reply: Reply, session: ResponderSession):
        """Continues the conversation on a fork of `session` at the stopped reply's kept point."""
        played = {line.id for line in self._ledger.between(0) if line.status == "played"}
        point = session.kept_point(played)
        lines = self._lines(reply)
        if point is None:
            gone = lines
        else:
            kept = session.kept_calls(point)
            gone = [line for line in lines if line.tool_use_id not in kept]
        fork = None
        if point is not None:
            self._fork.discard("the reply stops")
            self._fork.open(reply, partial(session.fork, point))
            fork = await self._fork.ready(reply)
        if fork is not None and await self._switch(fork, [line.id for line in gone], []):
            logger.debug("Reply stopped: gen={} point={}", reply.gen, point)
        else:
            logger.warning("Reply stop found no fork to rewind to: gen={}", reply.gen)
            self._ledger.drop([line.id for line in gone if line.status == "queued"])
            self._due = True
        if self._generation is reply:
            self._generation = None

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
        logger.debug("Reply held unheard: source_ref={}", source_ref)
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
        """Sends `batch` to the running generation or to a new query; returns the reply.

        A superseded listening reply whose fork is open leaves the conversation: the query goes
        to the fork, rewound to the point before that reply, and repeats the reply's own query.
        """
        started_ts = time.monotonic()
        heard = batch_heard(batch)
        generation = self._generation
        rewinds = self._can_rewind(generation)
        cut = (
            generation is not None
            and generation.state == "listening"
            and generation.task is not None
            and not generation.task.done()
        )
        if cut:
            assert generation is not None
            logger.debug(
                "Piece cuts the generation that still writes: gen={} utt={}",
                generation.gen,
                batch[-1].utterance_id,
            )
            await self._cut(generation)
        fork = None
        if rewinds:
            assert generation is not None
            fork = await self._fork.ready(generation)
        if fork is not None and generation is not None:
            fork = await self._switch_draft(fork, generation)
        if cut and fork is None and generation.streaming:
            self._due = True
        route = "session_fork" if fork is not None and generation is not None else "new_query"
        logger.debug(
            "Piece routed: gen={} sentences={} route={} took_s={:.2f}",
            None if generation is None else generation.gen,
            count_sentences(words(heard)),
            route,
            time.monotonic() - started_ts,
        )
        if generation is not None and generation.state == "listening":
            self._supersede(generation, framed=fork is None)
        whole = heard
        if generation is not None and (
            generation.utterance_id == batch[-1].utterance_id
            or (generation.abandoned and generation.committed)
        ):
            whole = join_heard([generation.since, heard])
        if fork is None or generation is None:
            unsent = generation is not None and not generation.streaming
            return self._start_generation(whole if unsent else heard, batch, since=whole)
        return self._start_generation(heard, batch, "\n".join(generation.since_anchor), whole)

    def _rewinds(self, generation: Reply) -> bool:
        """Returns whether a fork can take `generation` out of the conversation."""
        session = self._handover.session
        return (
            generation.state == "listening"
            and not generation.committed
            and generation.streaming
            and generation.anchor is not None
            and not generation.released
            and not generation.played
            and session is not None
        )

    def _can_rewind(self, generation: Reply | None) -> bool:
        """Returns whether a piece may rewind the listening reply `generation`.

        A listening reply past its rewind discards its fork.
        """
        if generation is None or generation.state != "listening":
            return False
        if self._rewinds(generation):
            return True
        self._fork.discard("the reply is past rewinding")
        return False

    async def _switch_draft(
        self, fork: ResponderSession, generation: Reply
    ) -> ResponderSession | None:
        """Switches to `fork`, which lacks the draft `generation`; returns `fork` or None."""
        gone = [line.id for line in self._lines(generation)]
        if not await self._switch(fork, gone, generation.said_ids):
            return None
        return fork

    async def _switch(self, fork: ResponderSession, gone: list[str], unsaid: list[str]) -> bool:
        """Makes `fork` the live session and retires the old one; returns whether it did.

        The lines `gone` leave the ledger and the turns `unsaid` return to the lines the next
        message carries.
        """
        async with self._lock:
            old, job_id = self._handover.session, self._handover.job_id
            if old is None or job_id is None:
                self._fork.retire(fork)
                return False
            self._handover.attach(fork, job_id)
            self._anchored = (None, [])
            self._ledger.drop(gone)
            self._due = False
            if self._prompt is not None:
                self._prompt.said.difference_update(unsaid)
        self._kept.append(old)
        self._fork.retire(old, keep_transcript=True)
        return True

    async def _watch_floor(self, subscription: Subscription):
        """Follows the floor and the agents.

        The count resets when a reply plays, a speech onset opens a fork, and each agent change
        updates the running count `MindActivity` carries.
        """
        async for event in subscription:
            if isinstance(event, AgentChanged):
                self._agents = event.running_count
                self._signal()
                continue
            if isinstance(event, PlaybackChanged):
                if event.playing and event.utterance_id is not None:
                    if self._generation is not None:
                        self._generation.played = True
                        self._opener_played = self._opener_played or self._generation.opened
                continue
            generation = self._generation
            session = self._handover.session
            if generation is None or session is None or not self._rewinds(generation):
                continue
            anchor = generation.anchor
            assert anchor is not None
            logger.debug(
                "Speech onset rewinds the listening reply: gen={} session={} anchor={}",
                generation.gen,
                anchor[0],
                anchor[1],
            )
            self._fork.open(generation, partial(session.fork, anchor))

    def _start_generation(
        self, heard: Heard, batch: list[Piece], prefix: str = "", since: Heard | None = None
    ) -> Reply:
        """Starts a listening reply on the words `heard`, after `prefix`, and returns it.

        `since` is the owner's speech since the anchor that the reply's query carries.
        """
        last = batch[-1]
        conversation_id = self._origin[0] or self._conversation_id
        generation = Reply(
            Exchange(self._bus, always=False),
            conversation_id,
            "listening",
            last.utterance_id,
            last.audio_end_ts,
        )
        if conversation_id is not None:
            generation.exchange.bind(conversation_id, last.utterance_id)
        generation.exchange.context, self._carry = self._carry, []
        generation.prefix = prefix
        generation.since = since if since is not None else heard
        generation.task = asyncio.create_task(self._listen_run(generation, heard))
        self._generation = generation
        logger.debug(
            "Listening reply started: gen={} utt={} audio_end_ts={:.2f} words={}",
            generation.gen,
            last.utterance_id,
            last.audio_end_ts,
            len(words(generation.since).split()),
        )
        return generation

    async def _listen_run(self, generation: Reply, heard: Heard):
        """Runs the listening reply under the lock, queueing its events and then the end marker."""
        session: ResponderSession | None = None
        try:
            await self.stopped()
            async with self._lock:
                if generation.abandoned:
                    return
                session = await self._connected()
                turn = TurnRecord.model_construct(channel="voice", text=words(heard))
                lines = self._context.speakers(turn)
                speech = self._context.speech(turn, heard)
                context = await self._context.for_turn(
                    generation.conversation_id or "",
                    time.time(),
                    self._prompt,
                )
                context = self._hearing.annotate(context, generation.utterance_id)
                generation.said_ids = list(context.said_ids)
                generation.riders = self._take_riders()
                if generation.abandoned:
                    self._put_back_riders(generation.riders)
                    generation.riders = []
                    return
                carried = _rider_lines(generation.riders)
                generation.carried_riders = bool(generation.riders)
                generation.exchange.context.extend(
                    [*carried, *lines, *speech, *_shown(context.text)]
                )
                if self._prompt is not None:
                    self._prompt.said.update(context.said_ids)
                try:
                    opener = await self._opener(generation, context.previous_line)
                except asyncio.CancelledError:
                    self._return_unreached(generation)
                    raise
                if generation.abandoned:
                    self._put_back_riders(generation.riders)
                    generation.riders = []
                    return
                generation.streaming = True
                at = len(self._handover.lines)
                self._handover.lines.extend(speech)
                riders = generation.riders
                query = (
                    [generation.prefix, *carried, *speech]
                    if generation.prefix
                    else [*carried, *lines, *speech]
                )
                stream = self._stream(
                    session,
                    "\n".join(query),
                    context,
                    generation.utterance_id or "listening",
                    generation,
                    record=False,
                    opener=opener,
                )
                first = True
                async for item in stream:
                    if first and isinstance(item, AnswerUnit):
                        first = False
                        logger.debug(
                            "Listening reply first sentence: gen={} took_s={:.2f}",
                            generation.gen,
                            time.monotonic() - generation.started_ts,
                        )
                    if not generation.reached:
                        generation.reached = True
                        self._reached(riders, at, carried)
                    generation.queue.put_nowait(item)
                    generation.mark_ready("nothing" if NOTHING in item.text else "words")
                if not generation.reached:
                    generation.reached = True
                    self._reached(riders, at, carried)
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
        """Puts back the riders of a query that ended before its first event."""
        if generation.reached:
            return
        self._put_back_riders(generation.riders)
        generation.riders = []

    async def _cut(self, generation: Reply):
        """Interrupts the generation's query at once and waits for its run."""
        generation.cut = True
        generation.decide(False)
        logger.debug("Reply cut: gen={} streaming={}", generation.gen, generation.streaming)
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

    def _supersede(self, generation: Reply, framed: bool = True):
        """Drops the sentences waiting in `generation` and its queued lines, and settles it.

        With `framed`, dropped speech makes the next message open with the `[Listening]` line.
        """
        logger.debug("Listening reply superseded: gen={} framed={}", generation.gen, framed)
        generation.decide(False)
        self._ledger.drop([line.id for line in self._lines(generation) if line.status == "queued"])
        if generation.supersede() and framed:
            self._due = True
        generation.settled = True
        self._settle(generation)
        if self._generation is generation:
            self._generation = None

    async def _clear_generation(self):
        """Cuts and supersedes the listening reply before a query of another kind."""
        self._fork.discard("another query runs")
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
        line = RENDERER.render([SignalLine(tag="Said aloud", label=None, text=said.rstrip())])
        at = len(self._handover.lines)
        self._handover.lines.append(line)
        exchange.said.append(line)
        self._last_said = SaidLine(exchange, len(exchange.said) - 1, at, line)

    def _played(self, generation: Reply, played: str):
        """Sets the `[Said aloud]` line of the released reply to the words that played."""
        last = self._last_said
        if last is not None and last.exchange is generation.exchange:
            last.set_heard(played, self._handover.lines)
        else:
            self._say(generation, played)
        self._last_said = None

    def lines_played(self, speech_ids: list[str]):
        """Records that the lines `speech_ids` played in full."""
        self._ledger.played(speech_ids)

    def _lines(self, generation: Reply) -> list[SpeechLine]:
        """Returns the ledger lines the query of `generation` opened."""
        return self._ledger.between(generation.speech_from, generation.speech_to)

    def _framed(self, text: str) -> str:
        """Returns `text` with the `[Listening]` line due and the catch-up lines before it."""
        if self._due:
            text = "\n".join([LISTENING, text])
            self._due = False
        if self._catch_up:
            text = "Before this message, the conversation went on:\n{}\n\n{}".format(
                "\n".join(self._catch_up), text
            )
            self._catch_up = []
        return text

    def _signal(self):
        """Publishes `MindActivity` when a generation, a tool call or the agent count changes."""
        running = self._running
        session = self._handover.session
        state = (
            running is not None and running.generating,
            session is not None and session.tool_running,
            self._agents,
        )
        if state != self._activity:
            self._activity = state
            self._bus.publish(MindActivity(
                    ts=time.time(), generating=state[0], tool=state[1], agents=state[2]
                ))

    async def _exchange(self, turn: TurnRecord) -> AsyncIterator[AnswerUnit]:
        await self._clear_generation()
        await self.stopped()
        async with self._lock:
            session = await self._connected()
            self._origin = (turn.conversation_id, turn.turn_id)
            heard = None if self._speakers is None else self._speakers.with_held(turn.utterance_id)
            speech = self._context.speech(turn, heard)
            lines = self._context.speakers(turn)
            text = "\n".join([*lines, *speech])
            context = await self._context.for_turn(
                turn.conversation_id, turn.t_start, self._prompt
            )
            context = self._hearing.annotate(context, turn.utterance_id)
            if self._prompt is not None:
                self._prompt.said.update(context.said_ids)
            riders = self._take_riders()
            carried = _rider_lines(riders)
            text = "\n".join([*carried, text])
            at = len(self._handover.lines)
            self._handover.lines.extend(speech)
            exchange = Exchange(self._bus, always=True)
            exchange.context = [*carried, *lines, *speech, *_shown(context.text)]
            exchange.bind(turn.conversation_id, turn.turn_id)
            reply = Reply(exchange, turn.conversation_id, "live")
            stream = self._stream(session, text, context, turn.turn_id, reply)
            absorbed, spoken = False, False
            try:
                async for item in stream:
                    if not absorbed:
                        self._reached(riders, at, carried)
                        absorbed = True
                    spoken = True
                    yield item
                if not absorbed:
                    self._reached(riders, at, carried)
            except UsagePausedError:
                if not absorbed:
                    self._put_back_riders(riders)
                await self._drop(session)
                if not spoken:
                    raise
            except ConnectionTroubleError as error:
                if not absorbed:
                    self._put_back_riders(riders)
                logger.warning("Responder query failed (role responder): {}", error)
                await self._drop(session)
                raise
            except BaseException:
                if not absorbed:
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
        opener: str | None = None,
    ) -> AsyncIterator[AnswerUnit]:
        """Streams the query `text` of `reply`.

        With `record` true the run adds its `[Said aloud]` line to the reply's exchange and ends
        the exchange; a run with `record` false leaves those to its consumer. An `opener`
        goes to the session as the first line of the reply.
        """
        exchange = reply.exchange
        self._running = self._latest = reply
        reply.generating = True
        self._signal()
        try:
            async for unit in self._query(session, text, context, ref, reply, record, opener):
                yield unit
        finally:
            reply.generating = False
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
        opener: str | None = None,
    ) -> AsyncIterator[AnswerUnit]:
        text = self._framed(text)
        reply.sent, reply.anchor = text, session.point
        reply.since_anchor = self._since(reply.anchor, text)
        reply.speech_from = self._ledger.mark()
        logger.debug(
            "Query sent: gen={} ref={} session={} anchor={} chars={}",
            reply.gen,
            ref,
            session.session_id,
            None if reply.anchor is None else reply.anchor[1],
            len(text),
        )
        if session.owns_point and not self._fork.opening:
            self._clear_kept()
        chunks: list[str] = []
        reply.cut = False
        before = session.result
        try:
            async for unit in session.stream(text, context, opener):
                chunks.append(unit.text)
                yield unit
        finally:
            reply.speech_to = self._ledger.mark()
            if record:
                self._said(chunks, reply)
        answer = "".join(chunks)
        result = session.result
        if not answer.strip() and not reply.cut and (result is before or result.is_error):
            raise ConnectionTroubleError(
                f"System 1's reply to {ref} ended without an answer: {result!r}"
            )
        if session.result is not None:
            self._trouble = False
            self._handover.watch(session.result.context_tokens)

    def _since(self, anchor: tuple[str, str] | None, text: str) -> list[str]:
        """Returns the message texts sent after `anchor`, `text` last, and keeps them as the latest.

        The texts of the query before continue the list while the anchor stays the same.
        """
        before, texts = self._anchored
        since = [*texts, text] if before == anchor and anchor is not None else [text]
        self._anchored = (anchor, since)
        return since

    def _said(self, chunks: list[str], reply: Reply):
        said = "".join(chunk for chunk in chunks if NOTHING not in chunk)
        if said and said.strip() and not reply.cut:
            exchange = reply.exchange
            line = RENDERER.render([SignalLine(tag="Said aloud", label=None, text=said.rstrip())])
            at = None
            if not reply.deferred:
                at = len(self._handover.lines)
                self._handover.lines.append(line)
            exchange.said.append(line)
            self._last_said = SaidLine(exchange, len(exchange.said) - 1, at, line)

    def _reached(self, riders: list["Rider"], at: int, carried: list[str]):
        """Settles the riders of a query that reached the session.

        The carried rider lines join the handover lines at `at`, ahead of the turn's speech.
        """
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
        """Marks the listening reply ready at its first tool call."""
        generation = self._running
        if generation is not None and generation.state == "listening" and name != SCHEMA_TOOL:
            generation.mark_ready("tool")
        self._signal()

    def _tool_done(self):
        self._signal()

    def _tool_called(self, call: ToolCall):
        self._tool_event(
            ToolCalled(
                ts=time.time(),
                call_id=call.id,
                name=call.name.removeprefix(JARVIS_PREFIX),
                args=json.dumps(call.input, ensure_ascii=False),
            )
        )

    def _tool_answered(self, outcome: ToolOutcome):
        self._tool_event(
            ToolAnswered(
                ts=time.time(),
                call_id=outcome.tool_use_id,
                result=" ".join(outcome.text.split()),
                failed=outcome.is_error,
            )
        )

    def _tool_event(self, event: ToolCalled | ToolAnswered):
        """Publishes a tool event as its reply commits.

        The event publishes at once when no reply runs or the running reply has committed. It is
        held while the running reply is undecided and dropped once that reply is superseded.
        """
        generation = self._running
        if generation is None or generation.committed:
            self._bus.publish(event)
        elif not generation.decided.is_set():
            generation.tool_events.append(event)

    def _publish_tool_events(self, generation: Reply):
        """Publishes the held tool events of `generation` in order and empties them."""
        events, generation.tool_events = generation.tool_events, []
        for event in events:
            self._bus.publish(event)

    async def _cleared(self) -> bool:
        """Returns whether a tool call of the running query may run: committed and not cut."""
        generation = self._running
        return generation is None or (
            await generation.cleared() and not generation.cut
        )

    def _received(self):
        """Publishes `TurnReceived` for the utterance of the running reply."""
        generation = self._running
        if generation is None or generation.utterance_id is None:
            return
        self._bus.publish(TurnReceived(ts=time.time(), utterance_id=generation.utterance_id))

    async def _summarise(
        self, summary: str | None, aged: list[str], job_id: str
    ) -> str | None:
        if self._learn is not None:
            self._learn()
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
            logger.debug(
            "Responder warm-up: session={} cost_usd={:.4f}", session.session_id, result.cost_usd
        )

    async def _prime(self, session: ResponderSession):
        async for _ in session.stream(PRIME, EMPTY):
            pass

    async def _install(
        self, session: ResponderSession, prompt: SessionPrompt, caught_up: list[str]
    ):
        self._prompt = prompt
        self._catch_up = caught_up
        self._ledger.reset()
        self._bus.publish(SessionHandedOver(ts=time.time()))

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
            await session.discard()
        except Exception:
            logger.exception("Responder session close after a usage limit failed")
        self._clear_kept()

    async def _follow_conversation(self, subscription: Subscription):
        async for event in subscription:
            if isinstance(event, ConversationStarted):
                self._conversation_id = event.conversation_id
            else:
                self._conversation_id = None
                self._origin = (None, None)

    async def _end(self, session: ResponderSession):
        if self._closing:
            await session.close()
            self._ended.append(session)
        else:
            await session.discard()

    async def _open(self):
        async with self._opening:
            if self._handover.session is None:
                session, job_id, prompt = await self._connect(
                    self._handover.summary, self._handover.carried()
                )
                self._handover.attach(session, job_id)
                self._prompt = prompt
                self._ledger.reset()

    async def _connect(
        self, summary: str | None, carried: list[str]
    ) -> tuple[ResponderSession, str, SessionPrompt]:
        rewind, self._resume_point = self._resume_point, None
        if rewind is not None:
            summary, carried = self._resume_seed
        job_id = new_id("responder")
        prompt = await self._context.session_prompt(job_id, summary, carried)
        session = ResponderSession(
            self._gateway,
            self._tools,
            self._ledger,
            self._config,
            self._read_roots,
            self._deny,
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
            files=self._files,
        )
        await session.open(prompt, rewind)
        return session, job_id, prompt


def _future() -> "asyncio.Future[Reply]":
    """Returns a future for a piece's reply whose unread failure stays silent."""
    future: asyncio.Future[Reply] = asyncio.get_running_loop().create_future()
    future.add_done_callback(lambda done: done.cancelled() or done.exception())
    return future


def _rider_lines(riders: list["Rider"]) -> list[str]:
    """Returns the injection lines of `riders`, oldest first."""
    return [line for rider in riders for line in rider.injection.lines]


def _shown(context: str) -> list[str]:
    """Returns the lines of a turn context the exchange shows, one entry per paradigm line."""
    return [line for line in ENTRY.split(context) if line and not line.startswith(OWN_LINES)]
