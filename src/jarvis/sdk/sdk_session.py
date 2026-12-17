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
    ThinkingBlock,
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
from jarvis.sdk.sdk_step import SdkStep
from jarvis.sdk.text_delta import TextDelta
from jarvis.sdk.thinking_delta import ThinkingDelta
from jarvis.sdk.thinking_started import ThinkingStarted
from jarvis.sdk.tool_call import ToolCall
from jarvis.sdk.tool_input_delta import ToolInputDelta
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
    record and in its `RunResult`, is the rise of that total since the previous run. Each
    tool result goes to the debug log with its tool's name, its outcome and the seconds from its
    call.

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

    `point` holds the session id and uuid of the end of the latest completed step of the query,
    the last transcript entry a fork of the session can resume up to: a main-thread assistant
    message that holds no tool call and some block beyond thinking, or the tool-result message
    that answers the last open call the session saw issued. Messages read after `interrupt()` or
    `abort()` leave it. `steps` lists the `SdkStep` of every step completed since the latest
    `ask()`, in order, each with the tool calls answered up to it (the calls an `ask()` injected
    come first); `point` is the last one. `keep_prompt()` puts the query's prompt echo first in
    `steps`, and makes it `point` while no step has completed. `tasks` holds the ids of the tasks
    the CLI process runs, from each task's start to its terminal status.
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
    ):
        self._client = client
        self._role = role
        self._job_id = job_id
        self._sink = sink
        self._bus = bus
        self._gate = gate
        self._tool_calls: dict[str, tuple[str, float]] = {}
        self._blocks: dict[int, tuple[str, str]] = {}
        self._messages = client.receive_messages()
        self._pending: asyncio.Future[Message | None] | None = None
        self._ended = False
        self._lock = asyncio.Lock()
        self._query = 0
        self._in_flight = False
        self._paused = False
        self._cut = False
        self._injected_ids: set[str] = set()
        self._issued: set[str] = set()
        self._session_id: str | None = None
        self._echo: str | None = None
        self._prompt_uuid: str | None = None
        self._done: list[str] = []
        self._started_ts = 0.0
        self._total_usd = 0.0
        self._run_usd: float | None = None
        self.point: tuple[str, str] | None = None
        self.steps: list[SdkStep] = []
        self.tasks: set[str] = set()

    async def ask(
        self, prompt: str, injected: list[dict[str, Any]] | None = None
    ) -> AsyncIterator[SdkMessage]:
        """Sends `prompt` and yields its messages.

        With `injected`, the prompt goes as a user message the CLI appends to the transcript
        without starting a turn (`shouldQuery` false); once the CLI acknowledges it with a
        zero-turn `ResultMessage`, which is metered and yielded as nothing, the `injected` message
        dicts go to the CLI in order, each assistant message naming the session's model, and the
        turn runs on the transcript they complete. An `interrupt()` that arrives before the
        acknowledgement ends the `ask()` with no injected line written and no turn started.

        Text arrives as `TextDelta`s when partial messages are on and as `AssistantText`s
        otherwise. With partial messages on, a thinking block's start arrives as
        `ThinkingStarted` and its streamed text as `ThinkingDelta`s, and a tool-use block's start
        as `ToolStarted` with the call's id, its input fragments as `ToolInputDelta`s, ahead of
        the `ToolCall` that carries its whole input. The stream ends with the
        `RunResult`, or ends early when `interrupt()` drains the query.
        """
        try:
            await self.interrupt()
            self._query += 1
            query = self._query
            self._started_ts = time.time()
            self._in_flight = True
            self._cut = False
            self._injected_ids = _tool_use_ids(injected or [])
            self._issued.clear()
            self._echo = None
            self._prompt_uuid = None
            self._done = sorted(self._injected_ids)
            self.steps = []
            failed = False
            logger.debug(
                "Query sent: role={} job={} prompt_chars={}", self._role, self._job_id, len(prompt)
            )
            if injected is None:
                await self._client.query(prompt)
            else:
                await self._client.query(_lines([_owner_line(prompt)]))
                while (message := await self._receive(query)) is not None:
                    if isinstance(message, ResultMessage):
                        break
                if self._cut:
                    return
                self._in_flight = True
                await self._client.query(_lines(_modelled(injected, self._client.options.model)))
            while (message := await self._receive(query)) is not None:
                if isinstance(message, ResultMessage):
                    failed = message.is_error and message.subtype == "success"
                async for item in self._translated(message):
                    yield item
                if isinstance(message, ResultMessage):
                    break
        except CONNECTION_ERRORS as error:
            self._in_flight = False
            logger.debug(
                "Query connection trouble: role={} job={} error={}",
                self._role,
                self._job_id,
                type(error).__name__,
            )
            raise ConnectionTroubleError(str(error)) from error
        if self._ended:
            raise ConnectionTroubleError("The Claude message stream ended")
        if self._paused and self._gate is not None:
            raise UsagePausedError(self._gate.refusal())
        if failed and not self._cut:
            raise ConnectionTroubleError("The Claude query ended in an error result")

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
        await self._client.interrupt()
        while await self._receive(query) is not None:
            pass

    async def close(self) -> None:
        """Disconnects the client and ends its CLI process."""
        session_id = None if self.point is None else self.point[0]
        logger.debug(
            "Session closed: role={} job={} session={}", self._role, self._job_id, session_id
        )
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
                    return None
                if isinstance(message, ResultMessage):
                    self._in_flight = False
                    await self._meter(message)
                return message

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
                block = message.event["content_block"]
                self._blocks[message.event.get("index", 0)] = (block["name"], block.get("id", ""))
                yield ToolStarted(name=block["name"], tool_use_id=block.get("id", ""))
            case StreamEvent(
                event={"type": "content_block_delta", "delta": {"type": "input_json_delta"}},
                parent_tool_use_id=None,
            ) if message.event.get("index", 0) in self._blocks:
                name, tool_use_id = self._blocks[message.event.get("index", 0)]
                yield ToolInputDelta(
                    name=name,
                    tool_use_id=tool_use_id,
                    partial_json=message.event["delta"].get("partial_json", ""),
                )
            case AssistantMessage(content=blocks):
                for block in blocks:
                    if isinstance(block, ToolUseBlock):
                        self._tool_calls[block.id] = (block.name, time.monotonic())
                        logger.debug(
                            "Tool use: role={} tool={} tool_use={}",
                            self._role,
                            block.name,
                            block.id,
                        )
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
                        call = self._tool_calls.pop(block.tool_use_id, None)
                        if call is not None:
                            logger.debug(
                                "Tool result: role={} tool={} outcome={} took_s={:.2f}",
                                self._role,
                                call[0],
                                "error" if block.is_error else "ok",
                                time.monotonic() - call[1],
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
                    output_tokens=(
                        None if message.usage is None else message.usage.get("output_tokens", 0)
                    ),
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

    def keep_prompt(self):
        """Puts the latest prompt echo first in `steps`; with no step completed it is the point."""
        if self._prompt_uuid is None or self._session_id is None:
            return
        entry = SdkStep(point=(self._session_id, self._prompt_uuid))
        if not self.steps or self.steps[0] != entry:
            self.steps.insert(0, entry)
        if len(self.steps) == 1:
            self.point = entry.point
        self._echo = None

    def _observe(self, message: Message | None):
        """Keeps `point` and `tasks` up to date with `message`."""
        match message:
            case (
                StreamEvent(session_id=str() as session_id, parent_tool_use_id=None)
                | ResultMessage(session_id=str() as session_id)
            ):
                self._session_id = session_id
            case AssistantMessage(
                parent_tool_use_id=None, session_id=str() as session_id, uuid=str() as uuid
            ) if not self._echoes_injected(message):
                self._session_id = session_id
                if not self._cut:
                    self._observe_assistant(message, session_id, uuid)
            case UserMessage(parent_tool_use_id=None, uuid=str() as uuid) if not self._cut:
                self._observe_user(message, uuid)
            case TaskStartedMessage():
                self.tasks.add(message.task_id)
            case TaskNotificationMessage():
                self.tasks.discard(message.task_id)
            case TaskUpdatedMessage() if (
                message.status or message.patch.get("status")
            ) in TERMINAL_TASK_STATUSES:
                self.tasks.discard(message.task_id)

    def _observe_assistant(self, message: AssistantMessage, session_id: str, uuid: str):
        calls = {block.id for block in message.content if isinstance(block, ToolUseBlock)}
        if calls:
            self._issued |= calls
        elif any(not isinstance(block, ThinkingBlock) for block in message.content):
            self._complete((session_id, uuid))

    def _complete(self, point: tuple[str, str]):
        """Records the step that ends at `point`."""
        self.point, self._echo = point, None
        self.steps.append(SdkStep(point=point, tool_use_ids=tuple(self._done)))

    def _observe_user(self, message: UserMessage, uuid: str):
        blocks = message.content if isinstance(message.content, list) else []
        answered = {block.tool_use_id for block in blocks if isinstance(block, ToolResultBlock)}
        if not answered:
            self._echo = self._prompt_uuid = uuid
        elif not answered <= self._injected_ids:
            self._issued -= answered
            self._done.extend(sorted(answered - self._injected_ids))
            if not self._issued and self._session_id is not None:
                self._complete((self._session_id, uuid))

    def _echoes_injected(self, message: AssistantMessage) -> bool:
        """Returns whether `message` carries a tool call of the lines `ask()` injected."""
        return any(
            isinstance(block, ToolUseBlock) and block.id in self._injected_ids
            for block in message.content
        )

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
        input_tokens, cache_read, cache_creation = _last_call(message.usage) or (None, None, None)
        logger.debug(
            "Query result: role={} session={} job={} turns={} duration_s={:.2f} cost_usd={} "
            "is_error={}",
            self._role,
            message.session_id,
            self._job_id,
            message.num_turns,
            record.finished_ts - record.started_ts,
            record.cost_usd,
            message.is_error,
        )
        logger.debug(
            "Query usage: role={} session={} input_tokens={} cache_read_tokens={} "
            "cache_creation_tokens={}",
            self._role,
            message.session_id,
            input_tokens,
            cache_read,
            cache_creation,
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


def holds(echo: str, prompt: str) -> bool:
    """Returns whether the echoed text holds `prompt`, whitespace folded."""
    return " ".join(prompt.split()) in " ".join(echo.split())


def _owner_line(prompt: str) -> dict[str, Any]:
    """Returns the user message dict that joins the transcript without starting a turn."""
    return {
        "type": "user",
        "message": {"role": "user", "content": prompt},
        "parent_tool_use_id": None,
        "shouldQuery": False,
    }


def _tool_use_ids(messages: list[dict[str, Any]]) -> set[str]:
    """Returns the ids of the tool calls in the assistant messages of `messages`."""
    return {
        block["id"]
        for message in messages
        if message["type"] == "assistant"
        for block in message["message"]["content"]
        if block.get("type") == "tool_use"
    }


def _modelled(messages: list[dict[str, Any]], model: str | None) -> list[dict[str, Any]]:
    """Returns `messages` with each assistant message naming `model`, as the CLI's own do."""
    return [
        {**message, "message": {"model": model, **message["message"]}}
        if message["type"] == "assistant"
        else message
        for message in messages
    ]


async def _lines(messages: list[dict[str, Any]]) -> AsyncIterator[dict[str, Any]]:
    for message in messages:
        yield message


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
