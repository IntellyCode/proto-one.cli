import asyncio
import contextlib
import time
from collections.abc import Callable

from loguru import logger

from jarvis.agents.agent_history import BEGIN, AgentHistory
from jarvis.agents.agent_notice import agent_notice, unsent
from jarvis.agents.agent_opener import AgentOpener
from jarvis.bus.event_bus import EventBus
from jarvis.contracts import (
    AgentEntry,
    AgentFinished,
    AgentMail,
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

POSTED = object()
"""Wakes the task of an open session: the inbox holds a new message."""


class Agent:
    """One agent: a Claude Code session Jarvis opens and holds on one task.

    `record` is the agent's stored state and `entries` its conversation in order: every main-thread
    and sub-agent text, tool call with its arguments, tool result, and message with its sender.
    Each entry is published as `AgentOutput` through `added`, and each change of the record
    reaches `changed`.

    `post()` puts a message into `record.inbox`, where it stays until the session takes it up: the
    session echoes each prompt it takes. While the agent is live, one task owns the process: it
    opens the session, hands it the inbox in order, at once also during a running turn, and closes
    it when a turn ends with the inbox empty. A post to an agent that is not live starts that task.
    `start()` starts it on the task; a session without a persisted id opens with `BEGIN`, the brief
    being in the system prompt.

    A turn's final text becomes `record.report`, and `AgentFinished` and its `Notice` are
    published, unless `interrupt()` cut the turn or the turn ends on a blocking question
    (`block()`) the agent has no answer to yet. A session that does not open, a stream that raises
    or ends and a query that ends in an error set status `failed`, with the reason in
    `record.error` and a `Notice`; the inbox keeps what the session did not take, and the next
    post sends it along.

    `stop()` interrupts and closes, status `stopped`; a message posted while it closes then wakes
    the agent. `close()` ends the process and leaves the status as it is.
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
        self._opener = opener
        self._history = history
        self._bus = bus
        self._changed = changed
        self._loaded = loaded
        self._clock = clock
        self.entries = [self._message_entry(mail) for mail in record.inbox]
        self._tasks: set[asyncio.Task[None]] = set()
        self._events: asyncio.Queue = asyncio.Queue()
        self._session: SdkSession | None = None
        self._stops = 0
        self._wake_after_stop = False
        self._question: AgentQuestion | None = None
        self._cut = False
        self._last_text = ""
        self._turn_ts = 0.0
        self._calls: dict[str, str] = {}

    def start(self) -> None:
        """Starts the agent on its task."""
        self._wake()

    def post(
        self,
        text: str,
        sender: AgentSender,
        question_id: str | None = None,
        answer: str | None = None,
    ) -> None:
        """Accepts `text` from `sender` into the inbox and starts an agent that is not live.

        An agent that is stopping starts again once its process is closed.

        Messages reach the agent in the order of the calls. With `question_id`, the message
        carries `answer` to that question and takes the place of an earlier answer to it.
        """
        for mail in [m for m in self.record.inbox if question_id and m.question_id == question_id]:
            if mail.handed:
                mail.question_id = None
            else:
                self.record.inbox.remove(mail)
        mail = AgentMail(sender=sender, text=text, question_id=question_id, answer=answer)
        self.record.inbox.append(mail)
        self._add(self._message_entry(mail))
        if self._stops:
            self._wake_after_stop = True
            self._changed(self.record)
        elif self.record.live:
            self._events.put_nowait(POSTED)
            self._changed(self.record)
        else:
            self._wake()

    def block(self, question: AgentQuestion) -> None:
        """Ends the running turn on `question`: the turn's text is no report until answered."""
        self._question = question

    async def interrupt(self) -> None:
        """Cuts the query in flight; the agent stays alive.

        Raises:
            ValueError: No session of the agent is open.
        """
        if self._session is None:
            raise ValueError(f"Agent {self.record.name} is {self.record.status}.")
        self._cut = True
        await self._session.abort()

    async def stop(self) -> None:
        """Interrupts the query in flight, closes the process and sets status `stopped`."""
        was_live = self.record.live
        self._stops += 1
        try:
            await self.close()
        finally:
            self._stops -= 1
        if self._stops:
            return
        if was_live:
            self.record.ended_ts = self._clock()
            self._set("stopped")
        if self._wake_after_stop:
            self._wake()

    async def close(self) -> None:
        """Ends the process and its task, and leaves the record as it is."""
        self._wake_after_stop = False
        tasks = list(self._tasks)
        for task in tasks:
            if not task.cancelling():
                task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    async def load_entries(self) -> None:
        """Puts the entries rebuilt from the persisted session in front of the live ones."""
        if self._loaded or self.record.session_id is None:
            return
        self._loaded = True
        try:
            history = await self._history.entries(self.record.session_id, self.record.started_ts)
        except BaseException:
            self._loaded = False
            raise
        self.entries[:0] = history

    def _wake(self) -> None:
        self.record.error = None
        self.record.ended_ts = None
        self._set("starting")
        task = asyncio.create_task(self._drive())
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _drive(self) -> None:
        """Runs one session after another until the inbox is empty or a session fails."""
        while await self._converse():
            if not self.record.inbox:
                self.record.ended_ts = self._clock()
                self._set("idle")
                return
            self._set("starting")

    async def _converse(self) -> bool:
        """Opens a session and serves it until a turn ends with the inbox empty.

        Returns:
            False when the session failed.
        """
        session: SdkSession | None = None
        reader: asyncio.Task[None] | None = None
        try:
            session = await self._open()
            self._events = events = asyncio.Queue()
            reader = asyncio.create_task(_read(session, events))
            self._session, self._question, self._cut = session, None, False
            self._turn_ts = self._clock()
            if self.record.session_id is None:
                await self._send(session, BEGIN)
            while True:
                for mail in [m for m in self.record.inbox if not m.handed]:
                    mail.handed = True
                    await self._send(session, self._prompt(mail))
                if self.record.status != "running":
                    self._set("running")
                event = await events.get()
                if isinstance(event, Exception):
                    raise event
                if event is None:
                    raise RuntimeError("The Claude process ended")
                if event is POSTED:
                    continue
                self._take(session, event)
                if isinstance(event, RunResult) and not self.record.inbox:
                    return True
        except asyncio.CancelledError:
            if self._stops and session is not None:
                with contextlib.suppress(Exception):
                    await session.abort()
            raise
        except Exception as error:
            logger.exception("Agent {} failed", self.record.name)
            self._fail(str(error))
            return False
        finally:
            self._session = None
            for mail in self.record.inbox:
                mail.handed = False
            if reader is not None:
                reader.cancel()
            if session is not None:
                await _close(session)
            if reader is not None:
                await asyncio.wait([reader])

    async def _open(self) -> SdkSession:
        resume = self.record.session_id is not None
        try:
            if resume:
                await self.load_entries()
            return await self._opener.open(self.record, resume)
        except Exception as error:
            raise RuntimeError(f"The session did not open: {error}") from error

    async def _send(self, session: SdkSession, prompt: str) -> None:
        try:
            await session.send(prompt)
        except Exception as error:
            raise RuntimeError(f"The message did not send: {error}") from error

    def _take(self, session: SdkSession, item: SdkMessage) -> None:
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
                self._taken(item.text)
            case RunResult():
                self._ended(item)

    def _taken(self, echo: str) -> None:
        """Drops from the inbox what `echo` shows the session took, and marks answers given."""
        handed = [mail for mail in self.record.inbox if mail.handed]
        alone = [mail for mail in handed if _folded(self._prompt(mail)) == _folded(echo)]
        taken = alone[:1] or [mail for mail in handed if holds(echo, self._prompt(mail))]
        for mail in taken:
            self.record.inbox.remove(mail)
            for question in self.record.questions:
                if question.question_id == mail.question_id:
                    question.answer, question.answered_ts = mail.answer, self._clock()
        if taken:
            self._changed(self.record)

    def _ended(self, result: RunResult) -> None:
        cut, self._cut = self._cut, False
        question, self._question = self._question, None
        asking = question is not None and question.answer is None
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
        self._turn_ts = self._clock()
        if outcome == "error":
            raise RuntimeError(f"The query ended in an error: {report or result.subtype}")
        if outcome == "report":
            self.record.report = report
            self._changed(self.record)
            self._report(report)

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

    def _fail(self, reason: str) -> None:
        self.record.error = reason
        self.record.ended_ts = self._clock()
        self._add(AgentEntry(ts=self._clock(), kind="text", text=f"The agent failed: {reason}"))
        self._set("failed")
        waiting = f"; {unsent(len(self.record.inbox))}" if self.record.inbox else ""
        self._tell(f"failed: {reason}{waiting}", self.record.ended_ts)

    def _prompt(self, mail: AgentMail) -> str:
        return self._history.tagged(mail.sender, mail.text)

    def _message_entry(self, mail: AgentMail) -> AgentEntry:
        return AgentEntry(ts=self._clock(), kind="message", text=mail.text, sender=mail.sender)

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


async def _read(session: SdkSession, events: asyncio.Queue) -> None:
    """Puts the session's stream on `events`: each message, then its error or None at its end."""
    try:
        async for item in session.receive():
            events.put_nowait(item)
    except Exception as error:
        events.put_nowait(error)
    else:
        events.put_nowait(None)


async def _close(session: SdkSession) -> None:
    """Closes `session`, to the end even when the caller is cancelled meanwhile."""
    closing = asyncio.create_task(session.close())
    try:
        await asyncio.wait([closing])
    finally:
        await asyncio.wait([closing])
        closing.exception()


def _folded(text: str) -> str:
    return " ".join(text.split())
