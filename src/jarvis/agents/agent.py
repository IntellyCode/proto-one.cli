import asyncio
import contextlib
import time
from collections.abc import Callable

from loguru import logger

from jarvis.agents.agent_history import BEGIN, AgentHistory
from jarvis.agents.agent_notice import agent_notice
from jarvis.agents.agent_opener import AgentOpener
from jarvis.bus.event_bus import EventBus
from jarvis.contracts import (
    AgentEntry,
    AgentFinished,
    AgentOutput,
    AgentQuestion,
    AgentRecord,
    AgentSender,
    AgentStatus,
)
from jarvis.sdk.assistant_text import AssistantText
from jarvis.sdk.prompt_echo import PromptEcho
from jarvis.sdk.run_result import RunResult
from jarvis.sdk.sdk_message import SdkMessage
from jarvis.sdk.sdk_session import SdkSession, holds
from jarvis.sdk.tool_call import ToolCall
from jarvis.sdk.tool_outcome import ToolOutcome


class Agent:
    """One agent: a Claude Code session Jarvis opens and holds on one task.

    `record` is the agent's stored state and `entries` its conversation in order: every main-thread
    and sub-agent text, tool call with its arguments, tool result, and message with its sender.
    Each entry is published as `AgentOutput` through `added`, and each change of the record
    reaches `changed`. `start()` opens the session and sends the opening message; the brief sits
    in the system prompt. `message()` sends a message; during a running query the Claude Code
    process queues it behind that query, and an agent that is not live reopens from its persisted
    session id with it. `interrupt()` cuts the query in flight. `stop()` interrupts and closes
    the process, status `stopped`. `close()` ends the process and leaves the status as it is.

    The session opens with replay, so the CLI echoes each prompt it takes up. A message sent
    while a turn runs is owed until its echo arrives: the CLI folds it into the running turn or
    runs it as a turn of its own, and either way the turn's result completes it. A message sent
    while the agent starts waits for the open and then goes in. A turn's result ends the turn: its
    final text becomes `record.report`, and `AgentFinished` and its `Notice` are published, unless
    `interrupt()` cut the turn or the turn ends on a blocking question (`block()`) whose answer
    has yet to reach the agent. Once the agent owes no echo its process closes and the status is
    `idle`: the agent holds its persisted session and `message()` reopens it. The agent is `running`
    while a turn runs or an echo is owed. A stream that raises or ends while the agent is live sets
    status `failed` with the reason in `record.error` and a `Notice` of the failure.
    """

    def __init__(
        self,
        record: AgentRecord,
        opener: AgentOpener,
        history: AgentHistory,
        bus: EventBus,
        changed: Callable[[AgentRecord], None],
        loaded: bool,
        clock: Callable[[], float] = time.time,
    ):
        self.record = record
        self.entries: list[AgentEntry] = []
        self._opener = opener
        self._history = history
        self._bus = bus
        self._changed = changed
        self._loaded = loaded
        self._clock = clock
        self._session: SdkSession | None = None
        self._reader: asyncio.Task[None] | None = None
        self._turn = False
        self._owed: list[str] = []
        self._question: AgentQuestion | None = None
        self._opened = asyncio.Event()
        self._opened.set()
        self._cut = False
        self._closing = False
        self._last_text = ""
        self._turn_ts = 0.0
        self._calls: dict[str, str] = {}

    async def start(self) -> None:
        """Opens the session and sends the opening message."""
        await self._launch(BEGIN, resume=False)

    async def message(self, text: str, sender: AgentSender) -> None:
        """Sends `text` from `sender`, reopening the session first when the agent is not live.

        Messages reach the agent in the order of the calls.

        Raises:
            ValueError: The agent holds no session to resume, or its open failed or was stopped
                while the message waited.
        """
        waited = self.record.status == "starting"
        if waited:
            await self._opened.wait()
        if self.record.live and self._session is not None:
            await self._send(self._history.tagged(sender, text), sender, text)
            return
        if waited and self.record.status != "idle":
            raise ValueError(f"Agent {self.record.name} is {self.record.status}.")
        if self.record.session_id is None:
            raise ValueError(f"Agent {self.record.name} holds no session to resume.")
        self.record.error = None
        self.record.ended_ts = None
        await self._launch(self._history.tagged(sender, text), resume=True, sender=sender, raw=text)

    def block(self, question: AgentQuestion) -> None:
        """Ends the running turn on `question`: the turn's text is no report until answered."""
        self._question = question

    async def interrupt(self) -> None:
        """Cuts the query in flight; the agent stays alive.

        Raises:
            ValueError: The agent is not live.
        """
        if self._session is None or not self.record.live:
            raise ValueError(f"Agent {self.record.name} is {self.record.status}.")
        if self._turn:
            self._cut = True
            await self._session.abort()

    async def stop(self) -> None:
        """Interrupts the query in flight, closes the process and sets status `stopped`."""
        if not self.record.live:
            return
        await self._shutdown(abort=True)
        self.record.ended_ts = self._clock()
        self._set("stopped")

    async def close(self) -> None:
        """Ends the process and leaves the record as it is."""
        await self._shutdown(abort=False)

    async def load_entries(self) -> None:
        """Puts the entries rebuilt from the persisted session in front of the live ones."""
        if self._loaded or self.record.session_id is None:
            return
        self._loaded = True
        self.entries[:0] = await self._history.entries(
            self.record.session_id, self.record.started_ts
        )

    async def _launch(
        self, prompt: str, resume: bool, sender: AgentSender | None = None, raw: str = ""
    ) -> None:
        self._closing = False
        self._opened.clear()
        self._set("starting")
        try:
            await self._open(prompt, resume, sender, raw)
        finally:
            self._opened.set()

    async def _open(self, prompt: str, resume: bool, sender: AgentSender | None, raw: str) -> None:
        try:
            if resume:
                await self.load_entries()
            self._session = await self._opener.open(self.record, resume)
        except Exception as error:
            logger.exception("Agent {} failed to open", self.record.name)
            await self._fail(f"The session did not open: {error}")
            return
        if self.record.status != "starting":
            await self._shutdown(abort=False)
            return
        self._reader = asyncio.create_task(self._read(self._session))
        await self._send(prompt, sender, raw)

    async def _send(self, prompt: str, sender: AgentSender | None, raw: str) -> None:
        assert self._session is not None
        if sender is not None:
            self._add(AgentEntry(ts=self._clock(), kind="message", text=raw, sender=sender))
        if self._turn:
            self._owed.append(prompt)
        else:
            self._turn_ts = self._clock()
        self._turn = True
        self._set("running")
        try:
            await self._session.send(prompt)
        except Exception as error:
            logger.exception("Agent {} failed to send", self.record.name)
            await self._fail(f"The message did not send: {error}")

    async def _read(self, session: SdkSession) -> None:
        try:
            async for item in session.receive():
                await self._take(session, item)
        except asyncio.CancelledError:
            raise
        except Exception as error:
            if not self._closing:
                logger.exception("Agent {} stream failed", self.record.name)
                await self._fail(str(error))
            return
        if not self._closing and self.record.live:
            await self._fail("The Claude process ended")

    async def _take(self, session: SdkSession, item: SdkMessage) -> None:
        if session.point is not None and session.point[0] != self.record.session_id:
            self.record.session_id = session.point[0]
            self._changed(self.record)
        match item:
            case AssistantText():
                self._last_text = item.text
                self._add(AgentEntry(ts=self._clock(), kind="text", text=item.text))
            case ToolCall():
                self._calls[item.id] = item.name
                self._add(
                    AgentEntry(
                        ts=self._clock(),
                        kind="tool_call",
                        tool=item.name,
                        arguments=item.input,
                        call_id=item.id,
                    )
                )
            case ToolOutcome():
                self._add(
                    AgentEntry(
                        ts=self._clock(),
                        kind="tool_result",
                        text=item.text,
                        tool=self._calls.get(item.tool_use_id),
                        call_id=item.tool_use_id,
                        is_error=item.is_error,
                    )
                )
            case PromptEcho():
                self._owed = [prompt for prompt in self._owed if not holds(item.text, prompt)]
            case RunResult():
                await self._ended(item)

    async def _ended(self, result: RunResult) -> None:
        cut, self._cut = self._cut, False
        question, self._question = self._question, None
        asking = question is not None and (question.answer is None or bool(self._owed))
        text, self._last_text = self._last_text, ""
        report = result.result or text
        outcome = (
            "cut"
            if cut
            else "error"
            if result.is_error
            else "asked"
            if asking
            else "report"
            if report
            else "empty"
        )
        logger.debug(
            "Agent finished: agent={} outcome={} duration_s={:.2f} cost_usd={}",
            self.record.name,
            outcome,
            self._clock() - self._turn_ts,
            result.cost_usd,
        )
        if not cut:
            if result.is_error:
                self._add(
                    AgentEntry(
                        ts=self._clock(),
                        kind="text",
                        text=f"The query ended in an error: {report or result.subtype}",
                    )
                )
            elif report and not asking:
                self.record.report = report
                self._changed(self.record)
                self._report(report)
        if not self._owed:
            await self._shutdown(abort=False)
            self.record.ended_ts = self._clock()
            self._set("idle")

    def _report(self, report: str) -> None:
        now = self._clock()
        self._bus.publish(
            AgentFinished(
                ts=now, agent_id=self.record.agent_id, name=self.record.name, report=report
            )
        )
        self._tell(f"finished: {report}", now)

    def _tell(self, news: str, ended_ts: float) -> None:
        key = f"agent@{self.record.agent_id}:{ended_ts}"
        self._bus.publish(agent_notice(self.record.name, key, news, ended_ts))

    async def _fail(self, reason: str) -> None:
        self.record.error = reason
        self.record.ended_ts = self._clock()
        self._add(AgentEntry(ts=self._clock(), kind="text", text=f"The agent failed: {reason}"))
        await self._shutdown(abort=False)
        self._set("failed")
        self._tell(f"failed: {reason}", self.record.ended_ts)

    async def _shutdown(self, abort: bool) -> None:
        self._closing = True
        session, self._session = self._session, None
        reader, self._reader = self._reader, None
        if session is not None:
            if abort and self._turn:
                with contextlib.suppress(Exception):
                    await session.abort()
            with contextlib.suppress(Exception):
                await session.close()
        self._turn = False
        self._owed = []
        self._question = None
        self._cut = False
        if reader is not None and reader is not asyncio.current_task():
            reader.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await reader

    def _add(self, entry: AgentEntry) -> None:
        self.entries.append(entry)
        self._bus.publish(AgentOutput(ts=entry.ts, agent_id=self.record.agent_id, entry=entry))

    def _set(self, status: AgentStatus) -> None:
        before = self.record.status
        self.record.status = status
        self._changed(self.record)
        if before != status:
            logger.debug(
                "Agent state changed: agent={} from={} to={}", self.record.name, before, status
            )
