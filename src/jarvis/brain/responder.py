import asyncio
import re
import time
from collections.abc import AsyncIterator
from pathlib import Path
from typing import get_args

from loguru import logger

from jarvis.brain.aside import Aside
from jarvis.brain.bridge_generator import BridgeGenerator
from jarvis.brain.context_assembler import ContextAssembler
from jarvis.brain.conversation_summarizer import ConversationSummarizer
from jarvis.brain.hearing_notes import HearingNotes
from jarvis.brain.jarvis_tools import JarvisTools
from jarvis.brain.responder_session import ResponderSession
from jarvis.brain.self_reference_check import SelfReferenceCheck
from jarvis.brain.session_prompt import SessionPrompt
from jarvis.brain.thinking_narrator import ThinkingNarrator
from jarvis.brain.turn_context import TurnContext
from jarvis.bus import EventBus
from jarvis.bus.subscription import Subscription
from jarvis.config.responder_config import ResponderConfig
from jarvis.contracts import ConversationEnded, HumourType, SpeechProposal, TurnRecord
from jarvis.ids import new_id
from jarvis.sdk import ClaudeGateway
from jarvis.sdk.run_result import RunResult
from jarvis.sdk.text_delta import TextDelta

HUMOUR_TAG = re.compile(r"⟨h:\s*(\w+)\s*⟩")
HUMOUR_TYPES = frozenset(get_args(HumourType))
CHARS_PER_TOKEN = 4
PRIME = "This session continues the conversation above. Reply with the single word: ready."
EMPTY = TurnContext(text="", injected_ids=[])


class Responder:
    """The mind: answers turns and phrases proposals, one session per conversation.

    A turn whose spoken prefix `router.answered()` names its whole social reply is answered by
    that line: the exchange joins the conversation's lines and the catch-up lines, and the mind
    stays silent. Every other turn goes to the mind, whose reply streams through the narrator:
    its spoken asides come first, each as its own line, then the answer. The asides join the
    conversation's lines and the catch-up lines too, so the mind reads them at the start of its
    next prompt. `prepare()` starts assembling a voice turn's context from the words heard at
    commit, and the turn's reply uses it when it answers a turn of that conversation; the
    `[hearing]` section of `hearing` joins every turn's context.

    Queries run one at a time under a lock. On `ConversationEnded` the session closes and the next
    one opens in the background with a fresh session prompt, so the next turn finds a connected
    client. A rotation that fails is logged, and the next turn opens the fresh session itself.
    Each turn's `injected_ids` are the session prompt's ids followed by the turn context's. Each
    finished reply sets `last_humour_types` from its `⟨h:<type>⟩` tags, and every internal name
    in it that `SelfReferenceCheck` matches is logged at WARNING with the turn or proposal it
    answers. A reply that ends without answer text, as an error or without a result, raises
    `RuntimeError` unless `interrupt()` cut it.

    Within one conversation the context rolls; a rotation clears the conversation's lines and
    summary, so each conversation starts clean. Every exchange adds one line per speaker to the
    conversation's lines. When a reply reports a context of at least `handover_at` tokens, a
    background handover summarises the lines before the most recent `carry_verbatim` tokens
    (4 characters per token) into the rolling summary, opens the next session seeded with the
    summary and those recent lines, primes its prompt cache with one query, and swaps it in under
    the lock, between two replies. The lines exchanged in the old session while the handover ran
    open the first prompt of the new session. A reply reporting at least `force_at` tokens starts
    a forced handover, which keeps the previous summary and carries the recent lines without
    summarising the ones before them. The first handover ready for the live session swaps in; a
    handover whose source session has been replaced or closed closes the session it opened. A
    failed handover, an unusable summary among its causes, is logged and keeps the live
    session; it starts again on the next reply at or above `handover_at`, or `force_at` for the
    forced one. `context_tokens` is the context size the latest reply reported.
    """

    def __init__(
        self,
        gateway: ClaudeGateway,
        context: ContextAssembler,
        tools: JarvisTools,
        summarizer: ConversationSummarizer,
        narrator: ThinkingNarrator,
        router: BridgeGenerator | None,
        hearing: HearingNotes,
        config: ResponderConfig,
        bus: EventBus,
        cwd: Path,
        owner: str,
    ):
        self._gateway = gateway
        self._context = context
        self._tools = tools
        self._summarizer = summarizer
        self._narrator = narrator
        self._router = router
        self._hearing = hearing
        self._config = config
        self._prepared: tuple[str, asyncio.Task[TurnContext]] | None = None
        self._cut = False
        self._bus = bus
        self._cwd = cwd
        self._owner = owner
        self._check = SelfReferenceCheck()
        self._lock = asyncio.Lock()
        self._origin: tuple[str | None, str | None] = (None, None)
        self._injected: list[str] = []
        self._humour: list[HumourType] = []
        self._session: ResponderSession | None = None
        self._prompt: SessionPrompt
        self._job_id: str
        self._subscription: Subscription | None = None
        self._rotation: asyncio.Task[None] | None = None
        self._lines: list[str] = []
        self._summary: str | None = None
        self._catch_up: list[str] = []
        self._handovers: set[asyncio.Task[None]] = set()
        self._tried: str | None = None
        self._forcing: asyncio.Task[None] | None = None

    @property
    def origin(self) -> tuple[str | None, str | None]:
        """Returns the conversation id and turn id of the latest answered turn."""
        return self._origin

    @property
    def job_id(self) -> str:
        """Returns the job id of the current session, the run id of the notes it saves."""
        return self._job_id

    @property
    def last_injected_ids(self) -> list[str]:
        """Returns the memory and trait ids injected into the latest query."""
        return self._injected

    @property
    def last_humour_types(self) -> list[HumourType]:
        """Returns the humour types tagged in the latest reply, in reply order."""
        return self._humour

    @property
    def last_result(self) -> RunResult | None:
        """Returns the `RunResult` of the latest completed query of the current session."""
        return None if self._session is None else self._session.result

    @property
    def context_tokens(self) -> int | None:
        """Returns the context size the current session's latest completed query reported."""
        result = self.last_result
        return None if result is None else result.context_tokens

    async def start(self):
        """Opens the session of the first conversation and starts rotating on conversation end."""
        self._cwd.mkdir(parents=True, exist_ok=True)
        await self._open()
        self._subscription = self._bus.subscribe(ConversationEnded)
        self._rotation = asyncio.create_task(self._rotate(self._subscription))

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
            handovers = list(self._handovers)
            for handover in handovers:
                handover.cancel()
            await asyncio.gather(*handovers, return_exceptions=True)
        finally:
            session, self._session = self._session, None
            if session is not None:
                await session.close()

    def prepare(self, conversation_id: str, text: str):
        """Starts assembling the context of the voice turn being committed, from `text`."""
        exclude = set(self._prompt.injected_ids) if self._session is not None else set()
        task = asyncio.create_task(
            self._context.for_turn(conversation_id, text, "voice", time.time(), exclude)
        )
        self._prepared = (conversation_id, task)

    async def respond(self, turn: TurnRecord, spoken_prefix: str | None) -> AsyncIterator[str]:
        """Streams the reply to `turn`, humour tags included.

        Args:
            turn: The user turn to answer.
            spoken_prefix: The bridge sentence already played, which the reply continues.

        Yields:
            The text deltas of the reply.
        """
        prepared, self._prepared = self._prepared, None
        async with self._lock:
            session = await self._connected()
            self._origin = (turn.conversation_id, turn.turn_id)
            heard = f"{self._owner}: {turn.text}"
            if self._router is not None and self._router.answered(spoken_prefix):
                self._injected, self._humour = [], []
                exchange = [heard, f"Jarvis: {spoken_prefix}"]
                self._lines += exchange
                self._catch_up += exchange
                logger.info("Turn {} answered in the social lane", turn.turn_id)
                return
            if prepared is not None and prepared[0] == turn.conversation_id:
                context = await prepared[1]
            else:
                context = await self._context.for_turn(
                    turn.conversation_id,
                    turn.text,
                    turn.channel,
                    turn.t_start,
                    set(self._prompt.injected_ids),
                )
            context = self._hearing.annotate(context, turn.text)
            self._injected = list(dict.fromkeys(self._prompt.injected_ids + context.injected_ids))
            text = turn.text
            if spoken_prefix is not None:
                said = spoken_prefix.rstrip(".")
                text = f"Already said aloud: {said}. Continue from it.\n\n{turn.text}"
            self._lines.append(heard)
            stream = self._stream(session, text, context, turn.turn_id, spoken_prefix, turn.text)
            async for chunk in stream:
                yield chunk

    async def deliver(self, proposal: SpeechProposal) -> AsyncIterator[str]:
        """Streams the phrasing of the instruction of `proposal`, without asides."""
        async with self._lock:
            session = await self._connected()
            self._injected = list(self._prompt.injected_ids)
            text = f"Tell {self._owner} now: {proposal.instruction}"
            async for chunk in self._stream(session, text, EMPTY, proposal.proposal_id, None, None):
                yield chunk

    async def interrupt(self):
        """Interrupts the running reply of the mind and drains its stream."""
        self._cut = True
        if self._session is not None:
            await self._session.interrupt()

    async def _stream(
        self,
        session: ResponderSession,
        text: str,
        context: TurnContext,
        ref: str,
        prefix: str | None,
        question: str | None,
    ) -> AsyncIterator[str]:
        self._humour = []
        if self._catch_up:
            text = "Before this message, the conversation went on:\n{}\n\n{}".format(
                "\n".join(self._catch_up), text
            )
            self._catch_up = []
        chunks: list[str] = []
        asides: list[str] = []
        self._cut = False
        before = session.result
        events = session.stream(text, context)
        try:
            said = [prefix] if prefix is not None else []
            async for item in self._narrator.narrate(question, said, events, session.interrupt):
                match item:
                    case Aside():
                        asides.append(item.text)
                        yield f"{item.text}\n"
                    case TextDelta():
                        chunks.append(item.text)
                        yield item.text
        finally:
            for aside in asides:
                line = f"Jarvis, thinking aloud: {aside}"
                self._lines.append(line)
                self._catch_up.append(line)
            if said := " ".join(filter(None, [prefix, "".join(chunks)])):
                self._lines.append(f"Jarvis: {said}")
        reply = "".join(chunks)
        result = session.result
        if not reply.strip() and not self._cut and (result is before or result.is_error):
            raise RuntimeError(f"The mind's reply to {ref} ended without an answer: {result!r}")
        self._humour = [kind for kind in HUMOUR_TAG.findall(reply) if kind in HUMOUR_TYPES]
        for match in self._check.matches(reply):
            logger.warning("Reply to {} names its internals: {!r}", ref, match)
        if session.result is not None and session.result.context_tokens is not None:
            self._watch(session.result.context_tokens)

    def _watch(self, tokens: int):
        if tokens >= self._config.force_at and (self._forcing is None or self._forcing.done()):
            logger.warning("Responder {} at {} tokens forces a handover", self._job_id, tokens)
            self._forcing = self._spawn(forced=True)
        elif tokens >= self._config.handover_at and self._tried != self._job_id:
            logger.info("Responder {} at {} tokens starts a handover", self._job_id, tokens)
            self._tried = self._job_id
            self._spawn(forced=False)

    def _spawn(self, forced: bool) -> asyncio.Task[None]:
        task = asyncio.create_task(self._hand_over(forced))
        self._handovers.add(task)
        task.add_done_callback(self._handovers.discard)
        return task

    async def _hand_over(self, forced: bool):
        source, snapshot = self._job_id, len(self._lines)
        cut = _cut(self._lines, CHARS_PER_TOKEN * self._config.carry_verbatim)
        aged, carried, summary = self._lines[:cut], self._lines[cut:], self._summary
        try:
            if aged and forced:
                logger.warning(
                    "Forced handover from {} carries {} lines and leaves {} earlier lines "
                    "unsummarised",
                    source,
                    len(carried),
                    len(aged),
                )
            elif aged:
                summary = await self._summarizer.summarize(summary, aged, source)
            session, prompt, job_id = await self._connect(summary, carried)
        except Exception:
            logger.exception(
                "Responder handover from {} failed; the session stays and the handover runs "
                "again on the next reply",
                source,
            )
            if not forced and self._tried == source:
                self._tried = None
            return
        try:
            async for _ in session.stream(PRIME, EMPTY):
                pass
            async with self._lock:
                old = self._session if self._job_id == source else None
                if old is not None:
                    self._session, self._prompt, self._job_id = session, prompt, job_id
                    self._summary, self._catch_up = summary, self._lines[snapshot:]
                    self._lines = self._lines[cut:]
        except asyncio.CancelledError:
            await session.close()
            raise
        except Exception:
            logger.exception("Responder handover from {} failed", source)
            await session.close()
            return
        if old is None:
            logger.info("Handover from {} found its session closed", source)
            await session.close()
            return
        logger.info(
            "Responder handed over from {} to {}: {} lines summarised, {} carried, {} caught up",
            source,
            job_id,
            0 if forced else len(aged),
            len(carried),
            len(self._catch_up),
        )
        await old.close()

    async def _connected(self) -> ResponderSession:
        if self._session is None:
            await self._open()
        return self._session

    async def _rotate(self, subscription: Subscription):
        async for _ in subscription:
            async with self._lock:
                session, self._session = self._session, None
                self._lines, self._summary, self._catch_up = [], None, []
                try:
                    if session is not None:
                        await session.close()
                    await self._open()
                except Exception:
                    logger.exception("Responder session rotation failed")

    async def _open(self):
        self._session, self._prompt, self._job_id = await self._connect(None, [])

    async def _connect(
        self, summary: str | None, carried: list[str]
    ) -> tuple[ResponderSession, SessionPrompt, str]:
        job_id = new_id("responder")
        prompt = await self._context.session_prompt(job_id, summary, carried)
        session = ResponderSession(self._gateway, self._tools, self._config, self._cwd, job_id)
        await session.open(prompt)
        return session, prompt, job_id


def _cut(lines: list[str], chars: int) -> int:
    total = 0
    for index in range(len(lines) - 1, -1, -1):
        total += len(lines[index]) + 1
        if total > chars:
            return index + 1
    return 0
