import asyncio
import time
from collections.abc import AsyncIterator
from pathlib import Path
from typing import TYPE_CHECKING

from loguru import logger

from jarvis.brain.context_assembler import ContextAssembler
from jarvis.brain.conversation_summarizer import ConversationSummarizer
from jarvis.brain.hearing_notes import HearingNotes
from jarvis.brain.jarvis_tools import JarvisTools
from jarvis.brain.responder_session import ResponderSession
from jarvis.brain.self_reference_check import SelfReferenceCheck
from jarvis.brain.session_prompt import SessionPrompt
from jarvis.brain.turn_context import TurnContext
from jarvis.bus import EventBus
from jarvis.bus.subscription import Subscription
from jarvis.config.responder_config import ResponderConfig
from jarvis.contracts import (
    AnswerUnit,
    ConversationEnded,
    HandoverState,
    HumourType,
    MindEvent,
    SignalLine,
    SpeechProposal,
    SystemPhase,
    TurnRecord,
    VoicePort,
)
from jarvis.ids import new_id
from jarvis.people.owner_name import OwnerName
from jarvis.sdk import ClaudeGateway
from jarvis.sdk.run_result import RunResult
from jarvis.sdk.sdk_session import ConnectionTroubleError, connection_trouble
from jarvis.sdk.usage_paused_error import UsagePausedError
from jarvis.signals.reply_reader import NOTHING
from jarvis.signals.signal_renderer import SignalRenderer
from jarvis.voice.rolling_handover import RollingHandover

if TYPE_CHECKING:
    from jarvis.turns.speaker_runs import SpeakerRuns

RENDERER = SignalRenderer()
PRIME = "This session continues the conversation above. Reply with the single word: ready."
WARM = "Reply with the single word: ready."
EMPTY = TurnContext(text="", injected_ids=[])


class Responder:
    """The mind: answers every turn and phrases proposals, one session per conversation.

    Every turn reaches the mind. The voice phrases the mind's thinking into asides and words each
    answer sentence; the mind reads the turn as paradigm lines: the `[Context]` lines of who
    spoke and who is present, then one speech line per speaker's run, read from `speakers` for a
    voice turn whose runs it built, and the owner's words otherwise. The mind answers
    `<|nothing|>` when the speech is meant for someone else, calls a tool when the turn needs an
    action, and otherwise answers. The previous turn's spoken record stays in the turn's context
    as the records carry it. `mind()` streams its reply as complete answer sentences and thinking
    paragraphs for the voice. Each exchange joins the conversation's lines and the catch-up lines
    as speech and `[Said aloud]` lines, so the mind reads it at the start of its next prompt; a
    `<|nothing|>` answer joins as nothing. `prepare()` starts assembling a voice turn's context
    from the words heard at commit, and the turn's reply uses it when it answers a turn of that
    conversation; the `[Hearing]` line of `hearing` joins the context of every voice turn.

    Queries run one at a time under a lock. On `ConversationEnded` the session closes and the next
    one opens in the background with a fresh session prompt, so the next turn finds a connected
    client. A rotation that fails is logged, and the next turn opens the fresh session itself.
    Each turn's `injected_ids` are the session prompt's ids followed by the turn context's. The
    turn context leaves out every id the session prompt and the session's earlier turns hold, so
    a memory enters a session at most once; a handover or a rotation opens a session whose prompt
    starts a fresh set. Each
    finished reply sets `last_humour_types` from the voice's tags, and every internal name in it
    that `SelfReferenceCheck` matches is
    logged at WARNING with the turn or proposal it answers. A reply that ends without answer
    text, as an error or without a result, raises `RuntimeError` unless `interrupt()` cut it.

    A turn refused while Claude usage is spent raises `UsagePausedError` carrying the gate's
    refusal line. A limit that lands mid-turn ends the turn, raises the line when no text has
    been produced, and discards the session. A query that meets a connection, timeout or API
    failure is logged at WARNING, discards the session and raises `ConnectionTroubleError`; the
    next turn opens a fresh session.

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
        bus: EventBus,
        cwd: Path,
        owner: OwnerName,
        voice: VoicePort,
        speakers: "SpeakerRuns | None" = None,
    ):
        self._speakers = speakers
        self._gateway = gateway
        self._context = context
        self._tools = tools
        self._summarizer = summarizer
        self._voice = voice
        self._hearing = hearing
        self._config = config
        self._prepared: tuple[str, asyncio.Task[TurnContext]] | None = None
        self._cut = False
        self._bus = bus
        self._cwd = cwd
        self._owner = owner
        self._check = SelfReferenceCheck()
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
    def voice(self) -> VoicePort:
        """Returns the voice that words the mind's output."""
        return self._voice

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

    def restore(self, state: HandoverState):
        """Sets the summary, the lines and the catch-up lines from `state`, before `start`."""
        self._handover.restore(state.summary, state.lines)
        self._catch_up = list(state.pending)

    def prepare(self, conversation_id: str, text: str):
        """Starts assembling the context of the voice turn being committed, from `text`."""
        exclude = self._held() if self._handover.session is not None else set()
        task = asyncio.create_task(
            self._context.for_turn(conversation_id, text, "voice", time.time(), exclude)
        )
        self._prepared = (conversation_id, task)

    async def mind(self, turn: TurnRecord) -> AsyncIterator[MindEvent]:
        """Streams the mind's output to `turn` as complete sentences and thinking paragraphs."""
        async for event in self._exchange(turn):
            yield event

    async def _exchange(self, turn: TurnRecord) -> AsyncIterator[MindEvent]:
        prepared, self._prepared = self._prepared, None
        async with self._lock:
            session = await self._connected()
            self._origin = (turn.conversation_id, turn.turn_id)
            heard = None if self._speakers is None else self._speakers.of(turn.utterance_id)
            present = [] if self._speakers is None else self._speakers.present()
            speech = self._context.speech(turn, heard)
            text = "\n".join([*self._context.speakers(turn, heard, present), *speech])
            if prepared is not None and prepared[0] == turn.conversation_id:
                context = await prepared[1]
            else:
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
            self._injected = list(
                dict.fromkeys(self._prompt_ids() + context.injected_ids)
            )
            self._handover.lines.extend(speech)
            stream = self._stream(session, text, context, turn.turn_id)
            spoken = False
            try:
                async for item in stream:
                    spoken = True
                    yield item
            except UsagePausedError:
                await self._drop(session)
                if not spoken:
                    raise
            except ConnectionTroubleError as error:
                logger.warning("Responder query failed (role responder): {}", error)
                await self._drop(session)
                raise

    async def deliver(self, proposal: SpeechProposal) -> AsyncIterator[str]:
        """Streams the phrasing of the instruction of `proposal`, without asides."""
        async with self._lock:
            try:
                session = await self._connected()
            except UsagePausedError as paused:
                yield str(paused)
                return
            except Exception as error:
                if not connection_trouble(error):
                    raise
                logger.warning("Responder deliver could not open (role responder): {}", error)
                yield self._voice.connection_line()
                return
            self._injected = list(self._prompt_ids())
            intent = f"Tell {self._owner.label} now: {proposal.instruction}"
            text = RENDERER.render([SignalLine(tag="Intent", label=None, text=intent)])
            spoken = False
            try:
                async for event in self._stream(session, text, EMPTY, proposal.proposal_id):
                    if isinstance(event, AnswerUnit):
                        spoken = True
                        yield event.text
            except UsagePausedError as paused:
                await self._drop(session)
                if not spoken:
                    yield str(paused)
            except ConnectionTroubleError as error:
                logger.warning("Responder deliver failed (role responder): {}", error)
                await self._drop(session)
                if not spoken:
                    yield self._voice.connection_line()

    async def interrupt(self):
        """Interrupts the running reply of the mind and drains its stream."""
        self._cut = True
        session = self._handover.session
        if session is not None:
            await session.interrupt()

    async def _stream(
        self,
        session: ResponderSession,
        text: str,
        context: TurnContext,
        ref: str,
    ) -> AsyncIterator[MindEvent]:
        if self._catch_up:
            text = "Before this message, the conversation went on:\n{}\n\n{}".format(
                "\n".join(self._catch_up), text
            )
            self._catch_up = []
        chunks: list[str] = []
        self._cut = False
        before = session.result
        try:
            async for item in session.stream(text, context):
                if isinstance(item, AnswerUnit):
                    chunks.append(item.text)
                yield item
        finally:
            if (said := "".join(chunks)) and said.strip() != NOTHING:
                line = SignalLine(tag="Said aloud", label=None, text=said)
                self._handover.lines.append(RENDERER.render([line]))
        reply = "".join(chunks)
        result = session.result
        if not reply.strip() and not self._cut and (result is before or result.is_error):
            raise ConnectionTroubleError(
                f"The mind's reply to {ref} ended without an answer: {result!r}"
            )
        for match in self._check.matches(reply):
            logger.warning("Reply to {} names its internals: {!r}", ref, match)
        if session.result is not None:
            self._handover.watch(session.result.context_tokens)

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
        session = ResponderSession(self._gateway, self._tools, self._config, self._cwd, job_id)
        await session.open(prompt)
        return session, job_id, prompt
