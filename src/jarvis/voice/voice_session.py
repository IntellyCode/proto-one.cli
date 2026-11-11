import asyncio
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import TYPE_CHECKING

from loguru import logger

from jarvis.config.voice_config import VoiceConfig
from jarvis.contracts import HandoverState, SignalLine, SystemPhase
from jarvis.ids import new_id
from jarvis.sdk import ClaudeGateway
from jarvis.sdk.run_result import RunResult
from jarvis.sdk.sdk_session import ConnectionTroubleError, SdkSession, connection_trouble
from jarvis.sdk.text_delta import TextDelta
from jarvis.sdk.usage_paused_error import UsagePausedError
from jarvis.signals.reply_reader import NOTHING
from jarvis.signals.signal_parser import SignalParser
from jarvis.signals.signal_renderer import SignalRenderer
from jarvis.voice.rolling_handover import RollingHandover

if TYPE_CHECKING:
    from jarvis.brain.conversation_summarizer import ConversationSummarizer

SPEECH_TAGS = frozenset({"Person", "Guest"})
INPUT_TAGS = SPEECH_TAGS | {"Thinking", "Unspoken"}
CONVERSATION_TAGS = SPEECH_TAGS | {"Said aloud"}
BUDGET_SPENT = "error_max_budget_usd"
PARSER = SignalParser()
RENDERER = SignalRenderer()


class BudgetSpentError(RuntimeError):
    """A voice query ended at the session's USD cap; the sentence retries on a new session."""


class VoiceSession:
    """One long-lived Haiku session that words the clauses of every turn.

    The session runs as role `voice` at the configured effort and thinking mode, with a system
    prompt holding the `voice.md` contract and the current style, and no tools. `word()` sends one
    segment and returns its reply. One query runs at a time under a lock, and the conversation
    the session holds carries across turns. `said()` adds a line the voice spoke before its next
    query. `unspoken()` queues a line the voice wrote that the room never heard; the next query
    opens with it as an `[Unspoken]` line. `word(draft=True)` leaves its reply out of the history
    until `said()` adds it. `interrupt()` stops the running query and drains it.

    The session history holds paradigm lines: each prompt's speech lines, a speech line once
    while it repeats from prompt to prompt, its `[Thinking]` and `[Unspoken]` lines, and each
    reply other than `<|nothing|>` as a `[Said aloud]` line. The handover summary reads the
    speech and
    `[Said aloud]` lines. A query that meets a
    connection failure drops the session and raises `ConnectionTroubleError`; the next clause
    opens a fresh session seeded with the summary and the most recent `carry_verbatim` lines.
    `RollingHandover` describes the handover at `handover_at` and `force_at`. The swap waits for
    the running query, so a clause in progress completes first, and `word()` reads the live
    session under the same lock, so a clause takes the session the swap installed. A query a
    usage limit refuses closes the session, and the next clause opens a fresh one. A query that
    ends at `max_budget_usd` hands over at once and raises `BudgetSpentError`, and the sentence
    retries on the new session.
    """

    def __init__(
        self,
        gateway: ClaudeGateway,
        config: VoiceConfig,
        prompt: Path,
        cwd: Path,
        style: Callable[[], Awaitable[str]],
        summarizer: "ConversationSummarizer",
    ):
        self._gateway = gateway
        self._config = config
        self._prompt = prompt
        self._cwd = cwd
        self._style = style
        self._summarizer = summarizer
        self._lock = asyncio.Lock()
        self._opening = asyncio.Lock()
        self._discarded: list[str] = []
        self._handover: RollingHandover[SdkSession, None] = RollingHandover(
            handover_at=config.handover_at,
            force_at=config.force_at,
            carry_verbatim=config.carry_verbatim,
            summarise=self._summarise,
            open_session=self._connect,
            close=lambda session: session.close(),
            lock=self._lock,
            label="Voice",
        )

    @property
    def available(self) -> bool:
        """Returns whether Claude usage is available."""
        return self._gateway.available

    @property
    def refusal(self) -> str:
        """Returns the gate's refusal line, empty when the gateway runs without a usage gate."""
        return self._gateway.refusal

    async def start(self) -> SystemPhase:
        """Connects the session, leaving it closed while usage is spent or Claude is unreachable.

        Returns:
            `ready` once the session is connected, `usage_paused` while usage is spent, and
            `failed` after connection trouble.
        """
        try:
            await self._connected()
        except UsagePausedError:
            logger.info("Voice session stays closed: usage paused")
            return "usage_paused"
        except Exception as error:
            if not connection_trouble(error):
                raise
            logger.warning("Voice session stays closed: {}", error)
            return "failed"
        return "ready"

    async def close(self):
        """Stops a running handover and disconnects the session."""
        await self._handover.close()

    def said(self, text: str):
        """Adds `text`, a line the voice spoke, to its history as a `[Said aloud]` line."""
        self._handover.lines.append(
            RENDERER.render([SignalLine(tag="Said aloud", label=None, text=text)])
        )

    def unspoken(self, text: str):
        """Queues `text`, a line the room never heard, as an `[Unspoken]` line of the next query."""
        self._discarded.append(text)

    def snapshot(self) -> HandoverState:
        """Returns the summary, the lines and the queued `[Unspoken]` lines."""
        return HandoverState(
            summary=self._handover.summary,
            lines=list(self._handover.lines),
            pending=list(self._discarded),
        )

    def restore(self, state: HandoverState):
        """Sets the summary, the lines and the queued `[Unspoken]` lines from `state`."""
        self._handover.restore(state.summary, state.lines)
        self._discarded = list(state.pending)

    async def word(self, prompt: str, draft: bool = False) -> str:
        """Sends `prompt` and returns the reply text, or the refusal line while usage is spent.

        A `draft` reply joins the history through `said()` once the room hears it.
        """
        if not self._gateway.available:
            return self._gateway.refusal
        carried = len(self._discarded)
        if carried:
            unspoken = [
                SignalLine(tag="Unspoken", label=None, text=line) for line in self._discarded
            ]
            prompt = f"{RENDERER.render(unspoken)}\n{prompt}"
        session: SdkSession | None = None
        result: RunResult | None = None
        parts: list[str] = []
        try:
            async with self._lock:
                session = await self._connected()
                async for message in session.ask(prompt):
                    match message:
                        case TextDelta():
                            parts.append(message.text)
                        case RunResult():
                            result = message
        except UsagePausedError:
            if session is not None:
                await self._drop(session)
            raise
        except ConnectionTroubleError:
            if session is not None:
                await self._drop(session)
            raise
        if result is not None and _budget_spent(result):
            changed = await self._handover.now()
            if not changed and session is not None:
                await self._drop(session)
            raise BudgetSpentError(f"Voice session ended at its budget: {result.result!r}")
        reply = "".join(parts)
        del self._discarded[:carried]
        for line in PARSER.parse(prompt):
            if line.tag in INPUT_TAGS:
                self._keep(line)
        if reply and reply.strip() != NOTHING and not draft:
            self.said(reply)
        self._handover.watch(None if result is None else result.context_tokens)
        return reply

    async def interrupt(self):
        """Interrupts the running query and drains it."""
        session = self._handover.session
        if session is not None:
            await session.interrupt()

    def _keep(self, line: SignalLine):
        text = RENDERER.render([line])
        if line.tag in SPEECH_TAGS:
            heard = [kept for kept in self._handover.lines if _tag(kept) in SPEECH_TAGS]
            if heard and heard[-1] == text:
                return
        self._handover.lines.append(text)

    async def _connected(self) -> SdkSession:
        async with self._opening:
            session = self._handover.session
            if session is None:
                session, job_id, _ = await self._connect(
                    self._handover.summary, self._handover.carried()
                )
                self._handover.attach(session, job_id)
        return session

    async def _connect(
        self, summary: str | None, carried: list[str]
    ) -> tuple[SdkSession, str, None]:
        job_id = new_id("voice")
        prompt = await self._prompt_file(job_id, summary, carried)
        return await self._open(job_id, prompt), job_id, None

    async def _drop(self, session: SdkSession):
        if self._handover.session is session:
            self._handover.detach()
        try:
            await session.close()
        except Exception:
            logger.exception("Voice session close after a usage limit failed")

    async def _open(self, job_id: str, prompt: Path) -> SdkSession:
        return await self._gateway.open(
            "voice",
            self._config.effort,
            job_id,
            system_prompt=prompt,
            cwd=self._cwd,
            max_turns=self._config.max_turns,
            max_budget_usd=self._config.max_budget_usd,
            partial=True,
            thinking=self._config.thinking,
            auto_compact=False,
        )

    async def _prompt_file(self, job_id: str, summary: str | None, carried: list[str]) -> Path:
        parts = [self._prompt.read_text().strip(), f"## How I talk now\n{await self._style()}"]
        if summary is not None or carried:
            lines = [
                "## This conversation so far",
                "The next message continues a conversation already under way.",
            ]
            if summary is not None:
                lines += ["Earlier, in summary:", summary]
            if carried:
                lines += ["Most recently, word for word:", *carried]
            parts.append("\n".join(lines))
        self._cwd.mkdir(parents=True, exist_ok=True)
        path = (self._cwd / f"{job_id}.md").absolute()
        path.write_text("\n\n".join(parts) + "\n")
        return path

    async def _summarise(
        self, summary: str | None, aged: list[str], job_id: str
    ) -> str | None:
        """Returns the summary of the conversation through `aged`, or `summary` without one."""
        conversation = [line for line in aged if _tag(line) in CONVERSATION_TAGS]
        if not conversation:
            return summary
        return await self._summarizer.summarize(summary, conversation, job_id)


def _budget_spent(result: RunResult) -> bool:
    """Returns whether `result` reports the session's USD cap."""
    return result.subtype == BUDGET_SPENT


def _tag(line: str) -> str | None:
    """Returns the tag of the history line `line`."""
    parsed = PARSER.parse(line)
    return parsed[0].tag if parsed else None
