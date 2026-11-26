import asyncio
import contextlib
import time
from collections.abc import AsyncIterator
from typing import Any

from claude_agent_sdk import (
    TERMINAL_TASK_STATUSES,
    AssistantMessage,
    ClaudeSDKClient,
    CLIConnectionError,
    Message,
    ProcessError,
    RateLimitEvent,
    ResultError,
    ResultMessage,
    StreamEvent,
    TaskNotificationMessage,
    TaskStartedMessage,
    TaskUpdatedMessage,
    TextBlock,
    ToolResultBlock,
    ToolUseBlock,
    UserMessage,
)
from loguru import logger

from jarvis.bus.event_bus import EventBus
from jarvis.contracts.events.sdk_run_recorded import SdkRunRecorded
from jarvis.contracts.literals import Role
from jarvis.contracts.records.sdk_run_record import SdkRunRecord
from jarvis.ids import new_id
from jarvis.sdk.assistant_text import AssistantText
from jarvis.sdk.injected_reply import InjectedReply
from jarvis.sdk.prompt_echo import PromptEcho
from jarvis.sdk.run_result import RunResult
from jarvis.sdk.run_sink import RunSink
from jarvis.sdk.sdk_message import SdkMessage
from jarvis.sdk.task_ended import TaskEnded
from jarvis.sdk.text_delta import TextDelta
from jarvis.sdk.thinking_delta import ThinkingDelta
from jarvis.sdk.thinking_started import ThinkingStarted
from jarvis.sdk.tool_call import ToolCall
from jarvis.sdk.tool_outcome import ToolOutcome
from jarvis.sdk.tool_started import ToolStarted
from jarvis.sdk.usage_gate import UsageGate
from jarvis.sdk.usage_paused_error import UsagePausedError

LIMIT_PROSE = (
    "5-hour limit",
    "weekly limit",
    "opus limit",
    "sonnet limit",
    "usage credit limit",
    "usage limit reached",
    "out of usage credits",
    "out of extra usage",
)
THROTTLE = "temporarily limiting requests"
CONNECTION_ERRORS = (CLIConnectionError, ProcessError, TimeoutError, ConnectionError)


class ConnectionTroubleError(RuntimeError):
    """A query ended because Claude could not be reached."""


def connection_trouble(error: BaseException) -> bool:
    """Returns whether `error` reports a connection, timeout or API failure."""
    return isinstance(error, (ConnectionTroubleError, *CONNECTION_ERRORS))


class SdkSession:
    """One connected `ClaudeSDKClient`, translated into `SdkMessage`s and metered.

    Each tool result arrives as a `ToolOutcome`. The calls, results and text of a sub-agent carry
    the id of the call that launched it as `agent`; the prompt a sub-agent receives yields no
    `PromptEcho`. A single message reader serves both `ask()` and
    `interrupt()`, guarded by a lock. The reader
    keeps its pending read of the client's message stream as session state and awaits it through
    `asyncio.shield`, so a cancelled `ask()` or `interrupt()` leaves the read running and the next
    reader takes its message. An `ask()` that starts while an earlier query is still in flight
    first interrupts and drains that query. `interrupt()` drains the query in flight when it is
    called, up to that query's `ResultMessage`; a query started afterwards keeps all of its
    messages. A message stream that ends during an `ask()` marks the session lost and raises
    `ConnectionTroubleError`; `interrupt()` returns when it ends. Every `ResultMessage` it reads
    becomes one `SdkRunRecord` in the sink and one `SdkRunRecorded` on
    the bus. A `ResultMessage` reports the session's running total; the cost of each run, in the
    record and in its `RunResult`, is the rise of that total since the previous run. With
    `log_chars` set, each tool result goes to the debug log with its tool's name, its first
    `log_chars` characters.

    Turns the CLI runs on its own, such as the turn after a background task ends, go aside:
    `aside()` reads the stream while no `ask()` or `interrupt()` reads it and yields a `TaskEnded`
    for each task notification and an `InjectedReply` with the main-thread text of each turn whose
    `ResultMessage` carries an origin other than `human`. Inside an `ask()` those notifications and
    results go aside too, and on a session opened with replay so does every assistant, stream and
    user message read before the echo of the asked prompt: the rest of a turn the CLI ran before
    it took the prompt up. Each result is metered.

    `append(prompt)` puts a prompt on the live client during an `ask()` of a session opened with
    replay. The CLI takes it up inside the running turn after a tool result, or as a turn of its
    own after the running one; either way it echoes the prompt. The `ask()` owes one echo per
    appended prompt, an echo that holds several prompts settles them all, and an echo of an
    appended prompt yields no `PromptEcho`. The `ask()` ends at the first `ResultMessage` once it
    owes none. An `interrupt()` while prompts are owed drains to their echo, interrupts again and
    drains the turn that runs them.

    `send()` puts a query on the live client and leaves every query in flight running;
    `receive()` yields the whole stream, one `RunResult` per query sent, in send order; and
    `abort()` interrupts the query in flight and leaves its aborted result to the reader.

    A rejected `RateLimitEvent`, a result whose error prose reports a usage limit, and a
    `ResultError` carrying that payload each pause the gate. `ask()` raises `UsagePausedError` with
    the gate's refusal line after the result that reports the limit; a successful result ends the
    pause. A query that ends in a connection, timeout or API failure, or in a `ResultMessage`
    with `is_error` and subtype `success` (the CLI's API-error result) left uncut by
    `interrupt()`, raises `ConnectionTroubleError` after its
    `RunResult`.

    `point` holds the session id and uuid of the latest main-thread assistant message read, the
    last transcript entry a fork of the session can resume up to, and `tasks` the ids of the
    tasks the CLI process runs, from each task's start to its terminal status.
    """

    def __init__(
        self,
        client: ClaudeSDKClient,
        role: Role,
        job_id: str,
        sink: RunSink,
        bus: EventBus,
        *,
        gate: UsageGate | None = None,
        log_chars: int | None = None,
    ):
        self._client = client
        self._role = role
        self._job_id = job_id
        self._sink = sink
        self._bus = bus
        self._gate = gate
        self._log_chars = log_chars
        self._tool_names: dict[str, str] = {}
        self._messages = client.receive_messages()
        self._pending: asyncio.Future[Message | None] | None = None
        self._ended = False
        self._lock = asyncio.Lock()
        self._query = 0
        self._in_flight = False
        self._paused = False
        self._cut = False
        self._asked = ""
        self._owed: list[str] = []
        self._echoed = True
        self._readers = 0
        self._quiet = asyncio.Event()
        self._quiet.set()
        self._busy = asyncio.Event()
        self._aside: asyncio.Queue[SdkMessage | None] = asyncio.Queue()
        self._foreign_text: list[str] = []
        self._replay = "replay-user-messages" in client.options.extra_args
        self._started_ts = 0.0
        self._total_usd = 0.0
        self._run_usd: float | None = None
        self.point: tuple[str, str] | None = None
        self.tasks: set[str] = set()

    async def ask(self, prompt: str) -> AsyncIterator[SdkMessage]:
        """Sends `prompt` and yields its messages.

        Text arrives as `TextDelta`s when partial messages are on and as `AssistantText`s
        otherwise. With partial messages on, a thinking block's start arrives as
        `ThinkingStarted` and its streamed text as `ThinkingDelta`s, and a tool-use block's start
        as `ToolStarted` ahead of the `ToolCall` that carries its input. The stream ends with the
        `RunResult`, or ends early when `interrupt()` drains the query.
        """
        self._reading(1)
        try:
            await self.interrupt()
            self._query += 1
            query = self._query
            self._started_ts = time.time()
            self._in_flight = True
            self._cut = False
            self._asked = prompt
            self._owed = []
            self._echoed = not self._replay
            failed = False
            await self._client.query(prompt)
            while (message := await self._receive(query)) is not None:
                if isinstance(message, ResultMessage):
                    failed = message.is_error and message.subtype == "success"
                async for item in self._translated(message):
                    yield item
                if isinstance(message, ResultMessage) and not self._owed:
                    break
        except CONNECTION_ERRORS as error:
            self._in_flight = False
            raise ConnectionTroubleError(str(error)) from error
        finally:
            self._reading(-1)
        if self._ended:
            raise ConnectionTroubleError("The Claude message stream ended")
        if self._paused and self._gate is not None:
            raise UsagePausedError(self._gate.refusal())
        if failed and not self._cut:
            raise ConnectionTroubleError("The Claude query ended in an error result")

    async def append(self, prompt: str) -> None:
        """Puts `prompt` on the live client while an `ask()` runs; the `ask()` owes its echo.

        Raises:
            RuntimeError: When no `ask()` runs or the session was opened without replay.
        """
        if not self._in_flight or not self._replay:
            raise RuntimeError("append needs a running ask() on a session opened with replay")
        self._owed.append(prompt)
        try:
            await self._client.query(prompt)
        except BaseException:
            self._owed.remove(prompt)
            raise

    async def aside(self) -> AsyncIterator[SdkMessage]:
        """Yields the `TaskEnded` and `InjectedReply` items of the stream until it ends.

        One consumer reads it for the session's lifetime; it reads the stream while no `ask()`
        or `interrupt()` reads it.
        """
        watcher = asyncio.create_task(self._watch())
        try:
            while (item := await self._aside.get()) is not None:
                yield item
        finally:
            watcher.cancel()

    async def send(self, prompt: str | list[dict[str, Any]]) -> None:
        """Sends `prompt` on the live client and leaves every query in flight running.

        A list prompt is the content blocks of one user message, such as text and an image.
        """
        self._started_ts = time.time()
        if isinstance(prompt, str):
            await self._client.query(prompt)
        else:
            await self._client.query(_message(prompt))

    async def receive(self) -> AsyncIterator[SdkMessage]:
        """Yields the live stream's messages, one `RunResult` per query sent, until it ends.

        The messages of every query sent with `send` arrive in the order the queries were
        sent, and each query ends with its `RunResult`. Every result is metered as one run.
        """
        try:
            while (message := await self._receive_any()) is not None:
                async for item in self._translated(message):
                    yield item
                if (
                    isinstance(message, ResultMessage)
                    and self._paused
                    and self._gate is not None
                ):
                    raise UsagePausedError(self._gate.refusal())
        except CONNECTION_ERRORS as error:
            raise ConnectionTroubleError(str(error)) from error

    async def abort(self) -> None:
        """Interrupts the query in flight and leaves its aborted result to the reader."""
        self._cut = True
        await self._client.interrupt()

    async def text(self, prompt: str) -> tuple[str, RunResult]:
        """Returns the full assistant text of one query and its `RunResult`."""
        parts: list[str] = []
        async for message in self.ask(prompt):
            match message:
                case TextDelta() | AssistantText():
                    parts.append(message.text)
                case RunResult():
                    result = message
        return "".join(parts), result

    async def interrupt(self) -> None:
        """Interrupts the running query and drains it up to its `ResultMessage`."""
        if not self._in_flight:
            return
        self._reading(1)
        try:
            query = self._query
            self._cut = True
            await self._client.interrupt()
            while await self._receive(query) is not None:
                pass
        finally:
            self._reading(-1)

    async def close(self) -> None:
        """Disconnects the client and ends its CLI process."""
        await self._client.disconnect()

    async def _receive(self, query: int) -> Message | None:
        async with self._lock:
            while True:
                if not self._in_flight or query != self._query:
                    return None
                try:
                    message = await self._next()
                except ResultError as error:
                    self._in_flight = False
                    detail = _limit_payload(error.data)
                    if detail is None or self._gate is None:
                        raise
                    await self._limited(detail, None)
                    return None
                if message is None:
                    self._in_flight = False
                    self._ended = True
                    self._aside.put_nowait(None)
                    return None
                if self._settles(message):
                    if self._cut:
                        await self._client.interrupt()
                    continue
                if self._goes_aside(message):
                    await self._foreign(message)
                    continue
                if isinstance(message, ResultMessage):
                    self._in_flight = bool(self._owed)
                    await self._meter(message)
                return message

    def _settles(self, message: Message) -> bool:
        """Returns whether `message` echoes owed prompts, and settles the ones it holds."""
        echo = _echo_text(message)
        if echo is None or not self._owed:
            return False
        left = [prompt for prompt in self._owed if not _holds(echo, prompt)]
        if len(left) == len(self._owed):
            return False
        self._owed = left
        return True

    def _goes_aside(self, message: Message) -> bool:
        """Returns whether `message`, read inside an `ask()`, belongs to a turn of the CLI's own."""
        if isinstance(message, TaskNotificationMessage):
            return True
        if isinstance(message, ResultMessage):
            return _origin(message) is not None
        if self._echoed:
            return False
        if (echo := _echo_text(message)) is not None and _holds(echo, self._asked):
            self._echoed = True
            return False
        return isinstance(message, (AssistantMessage, StreamEvent, UserMessage))

    async def _foreign(self, message: Message):
        """Sets aside `message` of a turn the CLI runs on its own."""
        match message:
            case TaskNotificationMessage():
                self._aside.put_nowait(
                    TaskEnded(
                        task_id=message.task_id,
                        status=message.status,
                        summary=message.summary,
                        during_query=self._in_flight and self._echoed,
                    )
                )
            case AssistantMessage(content=blocks, parent_tool_use_id=None):
                self._foreign_text += [b.text for b in blocks if isinstance(b, TextBlock)]
            case ResultMessage():
                await self._meter(message)
                origin = _origin(message)
                text, self._foreign_text = "".join(self._foreign_text), []
                if origin is not None:
                    self._aside.put_nowait(InjectedReply(text=text, origin=origin))

    async def _watch(self):
        """Reads the stream while no `ask()` or `interrupt()` reads it; sets every message aside."""
        while not self._ended:
            await self._quiet.wait()
            async with self._lock:
                if self._readers:
                    continue
                if self._pending is None:
                    self._pending = asyncio.ensure_future(anext(self._messages, None))
                busy = asyncio.ensure_future(self._busy.wait())
                try:
                    await asyncio.wait(
                        {self._pending, busy}, return_when=asyncio.FIRST_COMPLETED
                    )
                finally:
                    busy.cancel()
                if self._readers or not self._pending.done():
                    continue
                pending, self._pending = self._pending, None
                try:
                    message = pending.result()
                except Exception as error:
                    logger.warning("{} stream read between queries failed: {}", self._role, error)
                    continue
                self._observe(message)
                if message is None:
                    self._ended = True
                    self._aside.put_nowait(None)
                    return
                await self._foreign(message)

    def _reading(self, step: int):
        """Counts the running `ask()` and `interrupt()` calls; the watcher reads while none runs."""
        self._readers += step
        if self._readers:
            self._quiet.clear()
            self._busy.set()
        else:
            self._busy.clear()
            self._quiet.set()

    async def _receive_any(self) -> Message | None:
        async with self._lock:
            try:
                message = await self._next()
            except ResultError as error:
                detail = _limit_payload(error.data)
                if detail is None or self._gate is None:
                    raise
                await self._limited(detail, None)
                return None
            if message is None:
                self._ended = True
            elif isinstance(message, ResultMessage):
                await self._meter(message)
            return message

    async def _translated(self, message: Message) -> AsyncIterator[SdkMessage]:
        partial = self._client.options.include_partial_messages
        match message:
            case StreamEvent(
                event={"type": "content_block_delta", "delta": {"type": "text_delta"}},
                parent_tool_use_id=None,
            ):
                yield TextDelta(text=message.event["delta"]["text"])
            case StreamEvent(
                event={"type": "content_block_start", "content_block": {"type": "thinking"}},
                parent_tool_use_id=None,
            ):
                yield ThinkingStarted()
            case StreamEvent(
                event={"type": "content_block_delta", "delta": {"type": "thinking_delta"}},
                parent_tool_use_id=None,
            ):
                yield ThinkingDelta(text=message.event["delta"].get("thinking", ""))
            case StreamEvent(
                event={"type": "content_block_start", "content_block": {"type": "tool_use"}},
                parent_tool_use_id=None,
            ):
                yield ToolStarted(name=message.event["content_block"]["name"])
            case AssistantMessage(content=blocks):
                for block in blocks:
                    if isinstance(block, ToolUseBlock):
                        if self._log_chars is not None:
                            self._tool_names[block.id] = block.name
                        yield ToolCall(
                            name=block.name,
                            input=block.input,
                            id=block.id,
                            agent=message.parent_tool_use_id,
                        )
                    elif isinstance(block, TextBlock) and not partial:
                        yield AssistantText(text=block.text, agent=message.parent_tool_use_id)
            case RateLimitEvent(rate_limit_info=info) if info.status == "rejected":
                await self._limited(
                    f"Rate limit rejected: {info.rate_limit_type or 'usage'}",
                    info.resets_at,
                )
            case UserMessage(content=str() as text, parent_tool_use_id=None):
                yield PromptEcho(text=text)
            case UserMessage(content=list() as blocks, parent_tool_use_id=None) if (
                blocks and not any(isinstance(block, ToolResultBlock) for block in blocks)
            ):
                yield PromptEcho(
                    text=next((b.text for b in blocks if isinstance(b, TextBlock)), "")
                )
            case UserMessage(content=list() as blocks):
                for block in blocks:
                    if isinstance(block, ToolResultBlock):
                        text = _result_text(block.content)
                        if self._log_chars is not None:
                            logger.debug(
                                "{} tool {} returned{}: {}",
                                self._role,
                                self._tool_names.pop(block.tool_use_id, block.tool_use_id),
                                " an error" if block.is_error else "",
                                text[: self._log_chars],
                            )
                        yield ToolOutcome(
                            tool_use_id=block.tool_use_id,
                            text=text,
                            is_error=bool(block.is_error),
                            agent=message.parent_tool_use_id,
                        )
            case ResultMessage():
                call = _last_call(message.usage)
                yield RunResult(
                    session_id=message.session_id,
                    num_turns=message.num_turns,
                    cost_usd=self._run_usd,
                    stop_reason=message.stop_reason,
                    subtype=message.subtype,
                    is_error=message.is_error,
                    result=message.result,
                    context_tokens=None if call is None else sum(call),
                    input_tokens=None if call is None else call[0],
                    cache_read_tokens=None if call is None else call[1],
                    cache_creation_tokens=None if call is None else call[2],
                )

    async def _next(self) -> Message | None:
        if self._pending is None:
            self._pending = asyncio.ensure_future(anext(self._messages, None))
        with contextlib.suppress(Exception):
            await asyncio.shield(self._pending)
        pending, self._pending = self._pending, None
        message = pending.result()
        self._observe(message)
        return message

    def _observe(self, message: Message | None):
        """Keeps `point` and `tasks` up to date with `message`."""
        match message:
            case AssistantMessage(parent_tool_use_id=None, session_id=str(), uuid=str()):
                self.point = (message.session_id, message.uuid)
            case TaskStartedMessage():
                self.tasks.add(message.task_id)
            case TaskNotificationMessage():
                self.tasks.discard(message.task_id)
            case TaskUpdatedMessage() if (
                message.status or message.patch.get("status")
            ) in TERMINAL_TASK_STATUSES:
                self.tasks.discard(message.task_id)

    async def _meter(self, message: ResultMessage):
        total = message.total_cost_usd
        self._run_usd = None if total is None else max(0.0, total - self._total_usd)
        if total is not None:
            self._total_usd = max(self._total_usd, total)
        options = self._client.options
        record = SdkRunRecord(
            run_id=new_id("S"),
            role=self._role,
            model=options.model,
            effort=options.effort,
            job_id=self._job_id,
            started_ts=self._started_ts,
            finished_ts=time.time(),
            num_turns=message.num_turns,
            cost_usd=self._run_usd,
            stop_reason=message.stop_reason,
            is_error=message.is_error,
        )
        await self._sink.record(record)
        self._bus.publish(SdkRunRecorded(ts=record.finished_ts, record=record))
        await self._observed(message)

    async def _observed(self, message: ResultMessage):
        if self._gate is None:
            return
        detail = _limit(message)
        if detail is not None:
            await self._limited(detail, None)
        elif not message.is_error:
            await self._gate.observe_success()
            self._paused = False

    async def _limited(self, detail: str, resets_at: float | None):
        if self._gate is None:
            return
        await self._gate.observe_limit(detail, resets_at)
        self._paused = True


def _limit(message: ResultMessage) -> str | None:
    data = {
        "is_error": message.is_error,
        "result": message.result,
        "errors": message.errors,
    }
    return _limit_payload(data)


def _limit_payload(data: dict[str, Any] | None) -> str | None:
    if not data or not data.get("is_error"):
        return None
    texts = [data.get("result") or "", *(data.get("errors") or [])]
    for text in texts:
        folded = " ".join(text.lower().split())
        if THROTTLE in folded:
            continue
        if any(prose in folded for prose in LIMIT_PROSE):
            return " ".join(text.split())
    return None


def _origin(message: ResultMessage) -> str | None:
    """Returns the origin kind of a turn the CLI ran on its own, or None for the host's turn."""
    origin = message.origin
    if origin is None or origin.get("kind") == "human":
        return None
    return origin.get("kind")


def _holds(echo: str, prompt: str) -> bool:
    """Returns whether the echoed text holds `prompt`, whitespace folded."""
    return " ".join(prompt.split()) in " ".join(echo.split())


def _echo_text(message: Message) -> str | None:
    """Returns the prompt text of a replayed user message, or None for any other message."""
    if not isinstance(message, UserMessage) or message.parent_tool_use_id is not None:
        return None
    content = message.content
    if isinstance(content, str):
        return content
    if content and not any(isinstance(block, ToolResultBlock) for block in content):
        return "\n".join(block.text for block in content if isinstance(block, TextBlock))
    return None


async def _message(blocks: list[dict[str, Any]]) -> AsyncIterator[dict[str, Any]]:
    yield {
        "type": "user",
        "message": {"role": "user", "content": blocks},
        "parent_tool_use_id": None,
    }


def _result_text(content: str | list[dict[str, Any]] | None) -> str:
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    return "\n".join(
        part["text"] if part.get("type") == "text" else f"[{part.get('type', 'part')}]"
        for part in content
    )


def _last_call(usage: dict[str, Any] | None) -> tuple[int, int, int] | None:
    """Returns the input, cache-read and cache-creation tokens of the query's last model call."""
    if usage is None:
        return None
    call = (usage.get("iterations") or [usage])[-1]
    return (
        call.get("input_tokens", 0),
        call.get("cache_read_input_tokens", 0),
        call.get("cache_creation_input_tokens", 0),
    )
