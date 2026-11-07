import asyncio
import time
from collections.abc import AsyncIterator
from typing import Any

from claude_agent_sdk import (
    AssistantMessage,
    ClaudeSDKClient,
    Message,
    ResultMessage,
    StreamEvent,
    TextBlock,
    ToolUseBlock,
)

from jarvis.bus.event_bus import EventBus
from jarvis.contracts.events.sdk_run_recorded import SdkRunRecorded
from jarvis.contracts.literals import Role
from jarvis.contracts.records.sdk_run_record import SdkRunRecord
from jarvis.ids import new_id
from jarvis.sdk.assistant_text import AssistantText
from jarvis.sdk.run_result import RunResult
from jarvis.sdk.run_sink import RunSink
from jarvis.sdk.sdk_message import SdkMessage
from jarvis.sdk.text_delta import TextDelta
from jarvis.sdk.thinking_delta import ThinkingDelta
from jarvis.sdk.thinking_started import ThinkingStarted
from jarvis.sdk.tool_call import ToolCall


class SdkSession:
    """One connected `ClaudeSDKClient`, translated into `SdkMessage`s and metered.

    A single message reader serves both `ask()` and `interrupt()`, guarded by a lock. Every
    `ResultMessage` it reads becomes one `SdkRunRecord` in the sink and one `SdkRunRecorded` on
    the bus. A `ResultMessage` reports the session's running total; the cost of each run, in the
    record and in its `RunResult`, is the rise of that total since the previous run.
    """

    def __init__(
        self, client: ClaudeSDKClient, role: Role, job_id: str, sink: RunSink, bus: EventBus
    ):
        self._client = client
        self._role = role
        self._job_id = job_id
        self._sink = sink
        self._bus = bus
        self._messages = client.receive_messages()
        self._lock = asyncio.Lock()
        self._in_flight = False
        self._started_ts = 0.0
        self._total_usd = 0.0
        self._run_usd: float | None = None

    async def ask(self, prompt: str) -> AsyncIterator[SdkMessage]:
        """Sends `prompt` and yields its messages.

        Text arrives as `TextDelta`s when partial messages are on and as `AssistantText`s
        otherwise. With partial messages on, a thinking block's start arrives as
        `ThinkingStarted` and its streamed text as `ThinkingDelta`s. The stream ends with the
        `RunResult`, or ends early when `interrupt()` drains the query.
        """
        partial = self._client.options.include_partial_messages
        self._started_ts = time.time()
        self._in_flight = True
        await self._client.query(prompt)
        while (message := await self._receive()) is not None:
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
                case AssistantMessage(content=blocks):
                    for block in blocks:
                        if isinstance(block, ToolUseBlock):
                            yield ToolCall(name=block.name, input=block.input)
                        elif isinstance(block, TextBlock) and not partial:
                            yield AssistantText(text=block.text)
                case ResultMessage():
                    yield RunResult(
                        session_id=message.session_id,
                        num_turns=message.num_turns,
                        cost_usd=self._run_usd,
                        stop_reason=message.stop_reason,
                        is_error=message.is_error,
                        result=message.result,
                        context_tokens=_context_tokens(message.usage),
                    )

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
        await self._client.interrupt()
        while await self._receive() is not None:
            pass

    async def close(self) -> None:
        """Disconnects the client and ends its CLI process."""
        await self._client.disconnect()

    async def _receive(self) -> Message | None:
        async with self._lock:
            if not self._in_flight:
                return None
            message = await anext(self._messages)
            if isinstance(message, ResultMessage):
                self._in_flight = False
                await self._meter(message)
            return message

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


def _context_tokens(usage: dict[str, Any] | None) -> int | None:
    if usage is None:
        return None
    call = (usage.get("iterations") or [usage])[-1]
    return sum(
        call.get(key, 0)
        for key in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")
    )
