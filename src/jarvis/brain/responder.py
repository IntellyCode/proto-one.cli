import asyncio
import json
import re
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Coroutine
from pathlib import Path
from typing import TYPE_CHECKING, Any

from loguru import logger

from jarvis.brain.anchor import Anchor
from jarvis.brain.context_assembler import ContextAssembler
from jarvis.brain.conversation_summarizer import ConversationSummarizer
from jarvis.brain.exchange import Exchange
from jarvis.brain.hearing_notes import HearingNotes
from jarvis.brain.jarvis_tools import JarvisTools
from jarvis.brain.reply import Reply, join_heard, words
from jarvis.brain.responder_session import JARVIS_PREFIX, ResponderSession
from jarvis.brain.said_line import SaidLine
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
    MindActivity,
    Notice,
    PlaybackChanged,
    PlaybackCut,
    SessionHandedOver,
    SignalLine,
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
    from jarvis.turns.notices import Notices
    from jarvis.turns.speaker_runs import SpeakerRuns

RENDERER = SignalRenderer()
PRIME = "This session continues the conversation above. Reply with the single word: ready."
WARM = "Reply with the single word: ready."
EMPTY = TurnContext(text="")
END = object()
SCHEMA_TOOL = "ToolSearch"
ENTRY = re.compile(r"\n(?=\[[A-Z])")
OWN_LINES = ("[Said aloud]",)


class Responder:
    """System 1, the quick self: answers every turn and notice, one session per conversation.

    System 1 hears each turn as paradigm lines: the `[Context]` lines of how the turn reached it,
    then one speech line per run of the owner's words, read from `speakers.with_held` for a turn
    whose runs it built or joined with the speech held before it, and the owner's words for every
    other voice turn. It answers `<|nothing|>` for speech meant for someone else, calls a tool
    when the turn needs an action, and speaks through `speak` calls for every other turn.
    `mind()` and `inject()` stream the reply as complete answer sentences, the `text` of its
    `speak` calls, spoken as written. Each exchange
    joins the conversation's lines and the catch-up lines as speech, injection and `[Said aloud]`
    lines, so System 1 reads it at the start of its next prompt; a `<|nothing|>` answer joins as
    nothing. The `[Hearing]` line of `hearing` joins the context of every voice turn.

    `listen()` takes the words heard since the previous pause as one piece and returns a future
    resolved with the `Reply` that carries it. Every submission is a draft until the turn
    commits: the reply to a piece is `listening`, its answer sentences wait in its queue, its
    `ready` and `outcome` describe its latest piece, and the next piece replaces it. A tool call
    of a `listening` reply other than `speak` and `ToolSearch` waits for the verdict of its reply
    (`Reply.cleared`): the commit lets it run, and a later piece or a cut of the reply denies it,
    a committed reply's included. The first such call marks the reply ready with outcome `tool`.
    `mind()` releases the listening reply of the committed turn's utterance. The released reply's
    queued sentences stream, then the rest as they arrive.

    System 1's session holds exactly what happened in the world: the owner's words, the actions
    that completed and the speech he heard. There is one way out for a reply he did not hear:
    the session is rewound to the point before it, then asked. `Anchor` holds that point. A
    draft that has sent its query is rewound before the next draft's query, which carries the
    owner's whole utterance since the anchor as one message; a draft that has sent no query
    leaves nothing to rewind. `expect_more()`, called when he speaks again during a draft, opens
    the fork at the anchor ahead of that rewind and cuts nothing. The words of a draft join the
    conversation's lines once its turn commits. `drop_draft()` drops his words: the draft and
    its words leave the session, and the notices it carried keep waiting. A rewind continues the
    conversation on a fork of the session; a fork that fails to open is tried once more, and a
    second failure, like a point ahead of the session's first query, opens a fresh session
    primed from the conversation's lines. The retired session's transcript stays until a query
    starts on a session whose `point` names its own id, so a second rewind finds its anchor in
    the transcript the first one resumed from.

    Each `speak` call of a reply has a line in the `ledger`; `lines_played()` marks the lines a
    finished utterance played in full. `stop(cut)` is the one stop of a committed reply, called
    at a barge-in: it marks the lines the playback `cut` shows as played and closes the reply's
    tool gate, and a task lets the executing tool call finish (up to `turns.step_wait_s`),
    interrupts the reply and rewinds the session to `ResponderSession.kept_point`, the end of
    the last step that completed an action or whose speech played in full; later queries wait
    for the task. The speech lines after that point leave the ledger, and the reply's
    `[Said aloud]` line holds the words the room heard.

    With a `reflex`, each listening reply's query opens with the reflex's opener for the owner's
    words since the anchor: a `speak` call the session holds ahead of System 1's turn, whose line
    plays first when the turn commits and leaves with the draft when the draft rewinds. Once an
    opener's audio plays, the reflex stays off until that reply ends or is interrupted.

    `inject()` is the turn Jarvis starts for the waiting notices, a query of their lines alone.
    `injection_heard()` tells them once that turn ran to its end or was cut after its first
    sound. `drop_injection()` rewinds a turn cut before its first sound out of the session; a
    turn whose tool call completed stops as a committed reply does. Its notices keep waiting.
    A turn's query also carries the lines of every notice waiting in `notices`, ahead of its
    own; they are told once the turn committed and its query reached Claude. Each generation is
    one `Reply`, and the latest `[Said aloud]` line a release wrote is one `SaidLine`.
    `generating` is true while System 1 writes a `live` reply: a released reply, a turn's reply
    or the notices' reply. Each change of "a generation runs" or "a tool call runs" publishes
    `MindActivity`.

    Each reply publishes `ExchangeRecorded` when System 1's generation ends: the speech and
    context lines the turn carried, one `[Action]` line per tool call with its result, and the
    `[Said aloud]` text. An `inject()` reply publishes it when it said or did something, under its
    first notice's key. Each tool call of System 1 publishes `ToolCalled` as it is issued and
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
    next turn opens a fresh session. `failing` is true from such a failure until the next
    completed query. `inject()` yields the refusal line or `connection_line()` for the first of
    them and nothing while `failing` already held. `connection_trouble` is true from a spoken
    connection line until the next completed query.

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
        notices: "Notices | None" = None,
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
        self._notices = notices
        self._injected: Reply | None = None
        self._failing = False
        self._plugins = plugins
        self._chrome = chrome
        self._write_roots = write_roots or []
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
        self._expected = False
        self._ledger = ledger
        self._carry: list[str] = []
        self._conversation_id: str | None = None
        self._activity = (False, False, 0)
        self._agents = 0
        self._running: Reply | None = None
        self._latest: Reply | None = None
        self._rewinding: asyncio.Task[None] | None = None
        self._last_said: SaidLine | None = None
        self._trouble = False
        self._line_index = 0
        self._bus = bus
        self._cwd = cwd
        self._owner = owner
        self._lock = asyncio.Lock()
        self._opening = asyncio.Lock()
        self._anchor = Anchor()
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
        return self._handover.job_id or ""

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
        self._floor = self._bus.subscribe(PlaybackChanged, AgentChanged)
        self._floor_task = asyncio.create_task(self._watch_floor(self._floor))
        return phase

    async def close(self):
        """Stops following the conversation and handing over, then closes the session.

        Each step runs for the parts that started. The live session closes and its transcript
        stays until `delete_transcripts()`; `snapshot()` keeps the closed session's point.
        """
        self._closing = True
        generation = self._generation
        if generation is not None and generation.task is not None:
            await self._cut(generation)
        await self.stopped()
        session = self._handover.session
        self._closed_point = None if session is None else self._standing_point(session)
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
            await self._anchor.close()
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
            point=self._closed_point if session is None else self._standing_point(session),
            seed_summary=None if prompt is None else prompt.summary,
            seed_lines=[] if prompt is None else list(prompt.carried),
        )

    def _standing_point(self, session: ResponderSession) -> tuple[str, str] | None:
        """Returns the point of `session` up to which all it carries stands."""
        return self._anchor.point if self._anchor.holds(session) else session.point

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
        self._running.acted = self._running.acted or name != SCHEMA_TOOL
        call = f"{name}({json.dumps(args, ensure_ascii=False)}) -> {' '.join(result.split())}"
        self._running.exchange.actions.append(
            RENDERER.render([SignalLine(tag="Action", label=None, text=call)])
        )

    def listen(
        self, heard: Heard, utterance_id: str, audio_end_ts: float
    ) -> "asyncio.Future[Reply]":
        """Takes the piece `heard`, the words said since the previous piece, and returns its reply.

        `heard` covers the audio up to `audio_end_ts` of the utterance `utterance_id`. The reply
        is a draft that replaces the draft before it; the returned future holds it.
        """
        self._expected = False
        previous = self._generation
        since = unsent = heard
        if previous is not None:
            same = previous.utterance_id == utterance_id or (
                previous.abandoned and previous.committed
            )
            if same:
                since = join_heard([previous.since, heard])
                if not previous.streaming:
                    unsent = join_heard([previous.unsent, heard])
            if previous.state == "listening":
                self._replace(previous)
        conversation_id = self._origin[0] or self._conversation_id
        generation = Reply(
            Exchange(self._bus, always=False),
            conversation_id,
            "listening",
            utterance_id,
            audio_end_ts,
        )
        if conversation_id is not None:
            generation.exchange.bind(conversation_id, utterance_id)
        generation.since, generation.unsent = since, unsent
        generation.task = asyncio.create_task(self._listen_run(generation))
        self._generation = generation
        logger.debug(
            "Listening reply started: gen={} utt={} audio_end_ts={:.2f} words={}",
            generation.gen,
            utterance_id,
            audio_end_ts,
            len(words(since).split()),
        )
        future: asyncio.Future[Reply] = asyncio.get_running_loop().create_future()
        future.set_result(generation)
        return future

    def expect_more(self):
        """Opens the fork at the anchor ahead of the next draft; the owner speaks again."""
        self._expected = True
        self._prepare()

    def _prepare(self):
        session = self._handover.session
        if self._expected and session is not None:
            self._anchor.prepare(session)

    def drop_draft(self):
        """Drops the owner's words: the draft and its words leave the session."""
        self._expected = False
        draft = self._generation
        if draft is None or draft.state != "listening":
            return
        logger.debug("Draft dropped: gen={}", draft.gen)
        draft.exchange.context = []
        self._replace(draft)
        self._then(self._forget())

    async def _forget(self):
        self._catch_up[:0] = self._anchor.forget()

    def _replace(self, draft: Reply):
        """Takes `draft` off the floor and out of the session.

        Its sentences go and its tool calls are denied at once; the rewind runs as a task that
        later queries wait for.
        """
        draft.decide(False)
        draft.cut = True
        draft.abandoned = draft.abandoned or not draft.streaming
        draft.supersede()
        draft.settled = True
        self._settle(draft)
        self._generation = None
        self._then(self._withdraw(draft))

    async def _withdraw(self, reply: Reply):
        """Cuts `reply` and rewinds the session to the point before the query it holds."""
        await self._cut(reply)
        session = self._handover.session
        if session is None or not self._anchor.holds(session):
            return
        gone = [line.id for line in self._ledger.between(self._anchor.mark)]
        await self._rewind(session, self._anchor.point, gone, self._anchor.said_ids)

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

    async def _rewind(
        self,
        session: ResponderSession,
        point: tuple[str, str] | None,
        gone: list[str],
        unsaid: list[str],
    ):
        """Takes everything after `point` out of System 1's session.

        The conversation continues on a fork of `session` at `point`, or on a fresh session with
        no point or no fork. The speech lines `gone` leave the ledger and the turns `unsaid`
        return to the lines the next message carries.
        """
        started_ts = time.monotonic()
        fork = None if point is None else await self._anchor.take(session, point)
        async with self._lock:
            self._ledger.drop(gone)
            if self._handover.session is not session:
                if fork is not None:
                    self._anchor.retire(fork)
                return
            self._anchor.lose("the session is rewound")
            if self._prompt is not None:
                self._prompt.said.difference_update(unsaid)
            if fork is not None:
                self._handover.attach(fork, self.job_id)
        logger.debug(
            "Session rewound: anchor={} fork={} took_s={:.2f}",
            None if point is None else point[1],
            None if fork is None else fork.session_id,
            time.monotonic() - started_ts,
        )
        if fork is not None:
            self._kept.append(session)
            self._anchor.retire(session, keep_transcript=True)
            return
        await self._drop(session)
        try:
            await self._open()
        except Exception as error:
            logger.warning("Responder session stays closed after a rewind: {}", error)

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
        generation.state = "live"
        generation.decide(True)
        self._expected = False
        if generation.streaming:
            self._handover.lines.extend(self._anchor.settle())
        self._publish_tool_events(generation)
        await self._tell(generation)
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

    def inject(self, conversation_id: str) -> AsyncIterator[AnswerUnit]:
        """Streams System 1's reply to the waiting notices in `conversation_id`.

        A `<|nothing|>` reply yields nothing and joins the conversation's lines as nothing. A
        usage pause yields the refusal line and a connection failure `connection_line()`, each
        while `failing` is false. With no notice waiting, nothing is sent.
        """
        reply = Reply(Exchange(self._bus, always=False), conversation_id, "live")
        self._injected = reply
        return self._injection(reply)

    async def _injection(self, reply: Reply) -> AsyncIterator[AnswerUnit]:
        quiet = self._failing
        self.drop_draft()
        await self.stopped()
        conversation_id = reply.conversation_id
        if self._origin[0] != conversation_id:
            self._origin = (conversation_id, None)
        async with self._lock:
            try:
                session = await self._connected()
            except UsagePausedError as paused:
                self._failing = reply.failed = True
                if not quiet:
                    yield AnswerUnit(text=str(paused))
                return
            except Exception as error:
                if not connection_trouble(error):
                    raise
                logger.warning("Responder inject could not open (role responder): {}", error)
                self._failing = reply.failed = True
                if not quiet:
                    yield AnswerUnit(text=self.connection_line())
                return
            news = self._news()
            if reply.abandoned or not news:
                return
            reply.news, reply.news_at = news, len(self._handover.lines)
            reply.exchange.context = [notice.text for notice in news]
            reply.exchange.bind(conversation_id, news[0].key)
            reply.streaming = True
            spoken = False
            try:
                async for unit in self._stream(session, "", EMPTY, news[0].key, reply):
                    reply.reached = True
                    if NOTHING in unit.text:
                        continue
                    spoken = True
                    yield unit
                reply.reached = True
            except UsagePausedError as paused:
                self._failing = reply.failed = True
                await self._drop(session)
                if not spoken and not quiet:
                    yield AnswerUnit(text=str(paused))
            except ConnectionTroubleError as error:
                logger.warning("Responder inject failed (role responder): {}", error)
                self._failing = reply.failed = True
                await self._drop(session)
                if not spoken and not quiet:
                    yield AnswerUnit(text=self.connection_line())

    async def injection_heard(self):
        """Tells the notices of the turn Jarvis started, once it ran or sounded."""
        reply, self._injected = self._injected, None
        if reply is not None:
            self._anchor.settle()
            await self._tell(reply)

    def drop_injection(self):
        """Takes the turn Jarvis started, cut before its first sound, out of the session."""
        reply, self._injected = self._injected, None
        if reply is None or reply.failed:
            return
        reply.abandoned = True
        session = self._handover.session
        if not reply.streaming or session is None:
            return
        reply.cut = True
        self._played(reply, "")
        self._then(self._finish_drop(reply, session))

    async def _finish_drop(self, reply: Reply, session: ResponderSession):
        """Interrupts the dropped `reply` and rewinds the session to the point before it."""
        if reply.generating:
            await session.interrupt_after_step(self._step_wait_s)
        if reply.acted:
            await self._rewind_to_kept(reply, session)
            return
        await self._withdraw(reply)
        await self._forget()

    def _news(self) -> list[Notice]:
        return [] if self._notices is None else self._notices.waiting(time.time())

    async def _tell(self, reply: Reply):
        """Tells the notices of `reply` once its turn committed and its query reached Claude."""
        if reply.told or reply.failed or not (reply.news and reply.committed and reply.reached):
            return
        reply.told = True
        self._handover.lines[reply.news_at : reply.news_at] = [n.text for n in reply.news]
        await self._notices.told(reply.news)

    async def stop(self, cut: PlaybackCut | None = None):
        """Stops the running reply at a barge-in and starts the rewind of the session.

        `cut` is where playback stopped, None when nothing played. A draft is cut at once and
        its lines leave the ledger; the next piece rewinds it. A committed reply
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
            await self._cut(generation)
            self._ledger.drop(
                [line.id for line in self._lines(generation) if line.status == "queued"]
            )
            generation.supersede()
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
        if reply is None or session is None or reply.cut:
            return
        self._played_by(cut)
        if not reply.generating and not any(line.status == "queued" for line in self._lines(reply)):
            return
        logger.debug("Reply stops: gen={} generating={}", reply.gen, reply.generating)
        self._opener_played = False
        self._played(reply, "" if cut is None else cut.spoken_prefix)
        reply.cut = True
        self._then(self._finish_stop(reply, session))

    async def stopped(self):
        """Waits for the rewinds in progress."""
        if self._rewinding is not None:
            await asyncio.wait([self._rewinding])

    async def _finish_stop(self, reply: Reply, session: ResponderSession):
        """Waits for the executing call, interrupts `reply` and rewinds the session."""
        if reply.generating:
            await session.interrupt_after_step(self._step_wait_s)
        if reply.task is not None:
            await asyncio.gather(reply.task, return_exceptions=True)
        await self._rewind_to_kept(reply, session)

    def _played_by(self, cut: PlaybackCut | None):
        """Marks as played the lines the playback `cut` shows played in full."""
        if cut is None:
            return
        self._ledger.played(cut.played_ids)
        ids = [line.id for line in self._ledger.between(0)]
        if cut.speech_id in ids:
            self._ledger.played(ids[: ids.index(cut.speech_id)])

    async def _rewind_to_kept(self, reply: Reply, session: ResponderSession):
        """Rewinds the stopped `reply` to its kept point."""
        played = {line.id for line in self._ledger.between(0) if line.status == "played"}
        point = session.kept_point(played)
        gone = self._lines(reply)
        if point is not None:
            kept = session.kept_calls(point)
            gone = [line for line in gone if line.tool_use_id not in kept]
        await self._rewind(session, point, [line.id for line in gone], [])
        if self._generation is reply:
            self._generation = None

    async def _watch_floor(self, subscription: Subscription):
        """Follows the playback and the agents.

        An opener counts as played once audio starts, and each agent change updates the running
        count `MindActivity` carries.
        """
        async for event in subscription:
            if isinstance(event, AgentChanged):
                self._agents = event.running_count
                self._signal()
            elif event.playing and event.utterance_id is not None and self._generation:
                self._opener_played = self._opener_played or self._generation.opened

    async def _listen_run(self, generation: Reply):
        """Runs the listening reply under the lock, queueing its events and then the end marker."""
        session: ResponderSession | None = None
        try:
            await self.stopped()
            async with self._lock:
                if generation.abandoned:
                    return
                session = await self._connected()
                heard = generation.unsent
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
                if generation.abandoned:
                    return
                generation.news, generation.news_at = self._news(), len(self._handover.lines)
                news = [notice.text for notice in generation.news]
                carried, self._carry = self._carry, []
                generation.exchange.context = [
                    *carried,
                    *news,
                    *lines,
                    *speech,
                    *_shown(context.text),
                ]
                opener = await self._opener(generation, context.previous_line)
                if generation.abandoned:
                    return
                if self._prompt is not None:
                    self._prompt.said.update(context.said_ids)
                generation.streaming = True
                generation.speech = speech
                own = speech if self._anchor.texts else [*lines, *speech]
                stream = self._stream(
                    session,
                    "\n".join(own),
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
                        await self._tell(generation)
                    generation.queue.put_nowait(item)
                    generation.mark_ready("nothing" if NOTHING in item.text else "words")
                generation.reached = True
                await self._tell(generation)
        except (UsagePausedError, ConnectionTroubleError) as error:
            logger.warning("Listening reply failed (role responder): {}", error)
            self._failing = generation.failed = True
            generation.queue.put_nowait(error)
            if session is not None:
                await self._drop(session)
        except Exception as error:
            logger.exception("Listening reply failed")
            generation.failed = True
            generation.queue.put_nowait(error)
        finally:
            generation.queue.put_nowait(END)
            generation.mark_ready("ended")
            generation.finished = True
            self._settle(generation)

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

    def _settle(self, generation: Reply):
        """Ends the exchange of `generation` once its run ended and its units were settled."""
        if generation.closed or not (generation.finished and generation.settled):
            return
        generation.closed = True
        generation.exchange.end()
        if not generation.exchange.published and generation.listened:
            waiting = [] if generation.told else [n.text for n in generation.news]
            self._carry.extend(line for line in generation.exchange.context if line not in waiting)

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

    def _head(self) -> str:
        """Returns what opens the next message: the catch-up lines."""
        if not self._catch_up:
            return ""
        caught_up, self._catch_up = self._catch_up, []
        return "Before this message, the conversation went on:\n{}\n\n".format("\n".join(caught_up))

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
            self._bus.publish(
                MindActivity(ts=time.time(), generating=state[0], tool=state[1], agents=state[2])
            )

    async def _exchange(self, turn: TurnRecord) -> AsyncIterator[AnswerUnit]:
        self.drop_draft()
        await self.stopped()
        async with self._lock:
            session = await self._connected()
            self._origin = (turn.conversation_id, turn.turn_id)
            heard = None if self._speakers is None else self._speakers.with_held(turn.utterance_id)
            speech = self._context.speech(turn, heard)
            lines = self._context.speakers(turn)
            text = "\n".join([*lines, *speech])
            context = await self._context.for_turn(turn.conversation_id, turn.t_start, self._prompt)
            context = self._hearing.annotate(context, turn.utterance_id)
            if self._prompt is not None:
                self._prompt.said.update(context.said_ids)
            news = self._news()
            waiting = [notice.text for notice in news]
            exchange = Exchange(self._bus, always=True)
            exchange.context = [*waiting, *lines, *speech, *_shown(context.text)]
            exchange.bind(turn.conversation_id, turn.turn_id)
            reply = Reply(exchange, turn.conversation_id, "live")
            reply.news, reply.news_at = news, len(self._handover.lines)
            self._handover.lines.extend(speech)
            stream = self._stream(session, text, context, turn.turn_id, reply)
            spoken = False
            try:
                async for item in stream:
                    if not reply.reached:
                        reply.reached = True
                        await self._tell(reply)
                    spoken = True
                    yield item
                reply.reached = True
                await self._tell(reply)
            except UsagePausedError:
                self._failing = True
                await self._drop(session)
                if not spoken:
                    raise
            except ConnectionTroubleError as error:
                self._failing = True
                logger.warning("Responder query failed (role responder): {}", error)
                await self._drop(session)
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
        caught_up = list(self._catch_up)
        head = self._head()
        news = [notice.text for notice in reply.news]
        sent = head + "\n".join([*news, *self._anchor.texts, *([text] if text else [])])
        reply.speech_from = self._ledger.mark()
        logger.debug(
            "Query sent: gen={} ref={} session={} anchor={} chars={}",
            reply.gen,
            ref,
            session.session_id,
            None if session.point is None else session.point[1],
            len(sent),
        )
        if session.owns_point and not self._anchor.waiting:
            self._clear_kept()
        if reply.listened:
            self._anchor.add(head + text, reply.speech, caught_up)
        if reply.listened and reply.committed:
            self._handover.lines.extend(self._anchor.settle())
        elif reply.listened or reply is self._injected:
            self._anchor.hold(session, reply.speech_from, reply.said_ids)
            self._prepare()
        chunks: list[str] = []
        reply.cut = False
        before = session.result
        try:
            async for unit in session.stream(sent, context, opener):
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
            self._trouble = self._failing = False
            self._handover.watch(session.result.context_tokens)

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
        return generation is None or (await generation.cleared() and not generation.cut)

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
        self._anchor.lose("the session is handed over")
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
            self._anchor.lose("the session is gone")
        try:
            await session.discard()
        except Exception:
            logger.exception("Closing a dropped responder session failed")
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


def _shown(context: str) -> list[str]:
    """Returns the lines of a turn context the exchange shows, one entry per paradigm line."""
    return [line for line in ENTRY.split(context) if line and not line.startswith(OWN_LINES)]
