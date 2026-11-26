import asyncio
from collections import deque
from collections.abc import AsyncIterator, Callable
from typing import Any

from jarvis.sdk.assistant_text import AssistantText
from jarvis.sdk.prompt_echo import PromptEcho
from jarvis.sdk.run_result import RunResult
from jarvis.sdk.sdk_message import SdkMessage
from jarvis.sdk.text_delta import TextDelta
from jarvis.sdk.tool_call import ToolCall
from jarvis.sdk.tool_outcome import ToolOutcome
from jarvis.sdk.tool_started import ToolStarted


class Hold:
    """A script entry that keeps `ask()` streaming empty deltas until the session is interrupted.

    Args:
        interval_s: Seconds between empty deltas, the pace at which a waiting model emits them.
    """

    def __init__(self, interval_s: float = 0.02):
        self.interval_s = interval_s


class CallTool:
    """A script entry for a tool call that passes the session's `PreToolUse` hold first.

    It yields `ToolStarted`, awaits the hold the session was opened with, and yields the call and
    its outcome when the hold lets it run, or an error outcome with the denial's reason.
    """

    def __init__(self, name: str, input: dict | None = None):
        self.name = name
        self.input = input or {}


class Fail:
    """A script entry that raises `error` from `ask()`."""

    def __init__(self, error: Exception):
        self.error = error


class RunTool:
    """A script entry that runs a tool handler and yields its call.

    Args:
        name: The tool name the model calls.
        handler: The handler the SDK runs for the call.
        input: The call's input.
    """

    def __init__(
        self,
        name: str,
        handler: Callable[[dict], object],
        input: dict | None = None,
    ):
        self.name = name
        self.handler = handler
        self.input = input or {}


class FakeSdkSession:
    """Stand-in for `SdkSession` that replays one scripted message list per query.

    Each query records its prompt and takes the next script, one message per loop step. An
    `ask()` streams its script on its own; a `send()` hands its script to one feed that serves
    the queries in the order they were sent, and `receive()` yields what the feed produces. The
    feed opens each query with a `PromptEcho` of its prompt, as the CLI echoes a query when it
    takes it up; a scripted `PromptEcho` of the same prompt stands in for it. An `interrupt()`
    ends the running query before its next message. A `CallTool` entry runs its call through
    `hold`. A script that ends in `Hold` streams empty deltas until the session is interrupted. A
    `Fail` script entry ends the feed and raises its error from `receive()`. `put_aside(item)`
    hands `item` to the reader of `aside()`.
    """

    def __init__(
        self,
        asks: list[list[SdkMessage | Hold | Fail | RunTool | CallTool]],
        hold: Any = None,
    ):
        self._asks = deque(asks)
        self._hold = hold
        self._aside: asyncio.Queue[SdkMessage | None] = asyncio.Queue()
        self._scripts: asyncio.Queue = asyncio.Queue()
        self._stream: asyncio.Queue[SdkMessage | None] = asyncio.Queue()
        self._feeder: asyncio.Task | None = None
        self._error: Exception | None = None
        self.prompts: list[str] = []
        self.interrupts = 0
        self.closed = False
        self._interrupted = asyncio.Event()

    async def ask(self, prompt: str) -> AsyncIterator[SdkMessage]:
        """Records `prompt` and yields the next scripted message list."""
        self.prompts.append(prompt)
        self._interrupted.clear()
        for message in self._asks.popleft():
            if isinstance(message, Fail):
                raise message.error
            if isinstance(message, RunTool):
                await message.handler(message.input)
                yield ToolCall(name=message.name, input=message.input)
                continue
            if isinstance(message, CallTool):
                yield ToolStarted(name=message.name)
                decision = await self._hold({"tool_name": message.name}, None, None)
                denial = decision.get("hookSpecificOutput", {}).get("permissionDecisionReason")
                if denial is not None:
                    yield ToolOutcome(tool_use_id="t", text=denial, is_error=True)
                    continue
                yield ToolCall(name=message.name, input=message.input)
                yield ToolOutcome(tool_use_id="t", text="done", is_error=False)
                continue
            if isinstance(message, Hold):
                while not self._interrupted.is_set():
                    try:
                        await asyncio.wait_for(self._interrupted.wait(), message.interval_s)
                    except TimeoutError:
                        yield TextDelta(text="")
                return
            await asyncio.sleep(0)
            if self._interrupted.is_set():
                return
            yield message

    async def aside(self) -> AsyncIterator[SdkMessage]:
        """Yields the items handed to `put_aside` until the session closes."""
        while (item := await self._aside.get()) is not None:
            yield item

    def put_aside(self, item: SdkMessage) -> None:
        """Hands `item` to the reader of `aside()`."""
        self._aside.put_nowait(item)

    async def text(self, prompt: str) -> tuple[str, RunResult]:
        """Returns the joined text of the next script and its `RunResult`."""
        parts: list[str] = []
        async for message in self.ask(prompt):
            match message:
                case TextDelta() | AssistantText():
                    parts.append(message.text)
                case RunResult():
                    result = message
        return "".join(parts), result

    async def send(self, prompt: str) -> None:
        """Records `prompt` and queues it with its script behind the queries sent before it."""
        self.prompts.append(prompt)
        self._interrupted.clear()
        self._scripts.put_nowait((prompt, self._asks.popleft()))
        if self._feeder is None or self._feeder.done():
            self._feeder = asyncio.create_task(self._feed())

    async def receive(self) -> AsyncIterator[SdkMessage]:
        """Yields the messages the feed produces, until the session closes or the feed fails."""
        while True:
            message = await self._stream.get()
            if message is None:
                if self._error is not None:
                    raise self._error
                return
            yield message

    async def abort(self) -> None:
        """Interrupts the query in flight and leaves its aborted result to the reader."""
        self.interrupts += 1
        self._interrupted.set()

    async def interrupt(self) -> None:
        """Ends the running `ask()` before its next message."""
        self.interrupts += 1
        self._interrupted.set()

    async def close(self) -> None:
        """Marks the session closed."""
        self.closed = True
        self._stream.put_nowait(None)
        self._aside.put_nowait(None)

    async def _feed(self) -> None:
        while True:
            try:
                prompt, script = self._scripts.get_nowait()
            except asyncio.QueueEmpty:
                return
            if isinstance(prompt, list):
                prompt = next(block["text"] for block in prompt if block["type"] == "text")
            if not any(
                isinstance(message, PromptEcho) and message.text == prompt for message in script
            ):
                await self._stream.put(PromptEcho(text=prompt))
            for message in script:
                if isinstance(message, Fail):
                    self._error = message.error
                    await self._stream.put(None)
                    return
                if isinstance(message, RunTool):
                    await message.handler(message.input)
                    await self._stream.put(ToolCall(name=message.name, input=message.input))
                    continue
                if isinstance(message, Hold):
                    while not self._interrupted.is_set():
                        try:
                            await asyncio.wait_for(self._interrupted.wait(), message.interval_s)
                        except TimeoutError:
                            await self._stream.put(TextDelta(text=""))
                    return
                await asyncio.sleep(0)
                if self._interrupted.is_set():
                    return
                await self._stream.put(message)
