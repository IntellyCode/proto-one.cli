import asyncio
import contextlib
import time
from collections.abc import AsyncIterator
from typing import Any

from claude_agent_sdk import (
    AssistantMessage,
    ClaudeSDKClient,
    CLIConnectionError,
    Message,
    ProcessError,
    RateLimitEvent,
    ResultError,
    ResultMessage,
    StreamEvent,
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
from jarvis.sdk.prompt_echo import PromptEcho
from jarvis.sdk.run_result import RunResult
from jarvis.sdk.run_sink import RunSink
from jarvis.sdk.sdk_message import SdkMessage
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
ECHO_WAIT_S = 15.0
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
    called, up to that query's `ResultMessage` and, for every prompt appended and not yet taken
    up, through the turn that prompt starts: it interrupts that turn at the prompt's echo and
    drains it to its `ResultMessage`; a query started afterwards keeps all of its messages. A
    message stream that ends during an `ask()` marks the session lost and raises
    `ConnectionTroubleError`; `interrupt()` returns when it ends. Every `ResultMessage` it reads
    becomes one `SdkRunRecord` in the sink and one `SdkRunRecorded` on
    the bus. A `ResultMessage` reports the session's running total; the cost of each run, in the
    record and in its `RunResult`, is the rise of that total since the previous run. With
    `log_chars` set, each tool result goes to the debug log with its tool's name, its first
    `log_chars` characters.

    On a session opened with replay, `append(prompt)` puts a prompt on the live client while an
    `ask()` is in flight and owes one echo. An echo whose text holds an owed prompt settles it,
    and `ask()` ends at the first `ResultMessage` once nothing is owed: a prompt the CLI reads
    inside the running turn ends with that turn's result, and a prompt the CLI runs as a new turn
    ends with the result of that turn. Each result is metered.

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
        self._owed: list[str] = []
        self._replay = "replay-user-messages" in client.options.extra_args
        self._started_ts = 0.0
        self._total_usd = 0.0
        self._run_usd: float | None = None

    async def ask(self, prompt: str) -> AsyncIterator[SdkMessage]:
        """Sends `prompt` and yields its messages.

        Text arrives as `TextDelta`s when partial messages are on and as `AssistantText`s
        otherwise. With partial messages on, a thinking block's start arrives as
        `ThinkingStarted` and its streamed text as `ThinkingDelta`s, and a tool-use block's start
        as `ToolStarted` ahead of the `ToolCall` that carries its input. The stream ends with the
        `RunResult`, or ends early when `interrupt()` drains the query.
        """
        await self.interrupt()
        self._query += 1
        query = self._query
        self._started_ts = time.time()
        self._in_flight = True
        self._cut = False
        self._owed = []
        failed = False
        resulted = False
        try:
            await self._client.query(prompt)
            while (message := await self._receive_owed(query, resulted)) is not None:
                if isinstance(message, ResultMessage):
                    resulted = True
                    failed = message.is_error and message.subtype == "success"
                async for item in self._translated(message):
                    yield item
                if isinstance(message, ResultMessage) and not self._in_flight:
                    break
        except CONNECTION_ERRORS as error:
            self._in_flight = False
            raise ConnectionTroubleError(str(error)) from error
        if self._ended:
            raise ConnectionTroubleError("The Claude message stream ended")
        if self._paused and self._gate is not None:
            raise UsagePausedError(self._gate.refusal())
        if failed and not self._cut:
            raise ConnectionTroubleError("The Claude query ended in an error result")

    async def append(self, prompt: str) -> None:
        """Sends `prompt` on the live client while an `ask()` is in flight and owes its echo.

        Raises:
            RuntimeError: When the session has no replay or no query is in flight.
        """
        if not self._replay or not self._in_flight:
            raise RuntimeError("append needs a session with replay and a query in flight")
        self._owed.append(prompt)
        await self._client.query(prompt)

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
        query = self._query
        self._cut = True
        owed = bool(self._owed)
        resulted = False
        await self._client.interrupt()
        while (message := await self._receive_owed(query, resulted)) is not None:
            resulted = resulted or isinstance(message, ResultMessage)
            if owed and not self._owed:
                owed = False
                if resulted:
                    await self._client.interrupt()

    async def close(self) -> None:
        """Disconnects the client and ends its CLI process."""
        await self._client.disconnect()

    async def _receive_owed(self, query: int, resulted: bool) -> Message | None:
        """Reads the next message; once a result passed with prompts still owed, the wait ends.

        A prompt whose echo stays missing for `ECHO_WAIT_S` is dropped from the owed list, logged
        at WARNING, and the query ends.
        """
        if not (resulted and self._owed):
            return await self._receive(query)
        try:
            async with asyncio.timeout(ECHO_WAIT_S):
                return await self._receive(query)
        except TimeoutError:
            logger.warning("No echo for {} appended prompts in {} s", len(self._owed), ECHO_WAIT_S)
            self._owed = []
            self._in_flight = False
            return None

    async def _receive(self, query: int) -> Message | None:
        async with self._lock:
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
            elif (echo := _echo_text(message)) is not None:
                self._settle(echo)
            elif isinstance(message, ResultMessage):
                self._in_flight = bool(self._owed)
                await self._meter(message)
            return message

    def _settle(self, echo: str):
        self._owed = [prompt for prompt in self._owed if prompt not in echo]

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
                event={"type": "content_block_delta", "delta": {"type": "text_delta"}}
            ):
                yield TextDelta(text=message.event["delta"]["text"])
            case StreamEvent(
                event={"type": "content_block_start", "content_block": {"type": "thinking"}}
            ):
                yield ThinkingStarted()
            case StreamEvent(
                event={"type": "content_block_delta", "delta": {"type": "thinking_delta"}}
            ):
                yield ThinkingDelta(text=message.event["delta"].get("thinking", ""))
            case StreamEvent(
                event={"type": "content_block_start", "content_block": {"type": "tool_use"}}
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
        return pending.result()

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
