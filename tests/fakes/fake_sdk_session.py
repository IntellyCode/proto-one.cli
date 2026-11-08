import asyncio
from collections import deque
from collections.abc import AsyncIterator, Callable

from jarvis.sdk.assistant_text import AssistantText
from jarvis.sdk.run_result import RunResult
from jarvis.sdk.sdk_message import SdkMessage
from jarvis.sdk.text_delta import TextDelta
from jarvis.sdk.tool_call import ToolCall


class Hold:
    """A script entry that keeps `ask()` streaming empty deltas until the session is interrupted.

    Args:
        interval_s: Seconds between empty deltas, the pace at which a waiting model emits them.
    """

    def __init__(self, interval_s: float = 0.02):
        self.interval_s = interval_s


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
    """Stand-in for `SdkSession` that replays one scripted message list per `ask()` call.

    Each `ask()` records its prompt and yields the next script, one message per loop step. An
    `interrupt()` ends the running `ask()` before its next message. A script that ends in `Hold`
    streams empty deltas until the session is interrupted.
    """

    def __init__(self, asks: list[list[SdkMessage | Hold | Fail | RunTool]]):
        self._asks = deque(asks)
        self.prompts: list[str] = []
        self.interrupts = 0
        self.closed = False
        self._interrupted = False

    async def ask(self, prompt: str) -> AsyncIterator[SdkMessage]:
        """Records `prompt` and yields the next scripted message list."""
        self.prompts.append(prompt)
        self._interrupted = False
        for message in self._asks.popleft():
            if isinstance(message, Fail):
                raise message.error
            if isinstance(message, RunTool):
                await message.handler(message.input)
                yield ToolCall(name=message.name, input=message.input)
                continue
            if isinstance(message, Hold):
                while not self._interrupted:
                    await asyncio.sleep(message.interval_s)
                    if not self._interrupted:
                        yield TextDelta(text="")
                return
            await asyncio.sleep(0)
            if self._interrupted:
                return
            yield message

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

    async def interrupt(self) -> None:
        """Ends the running `ask()` before its next message."""
        self.interrupts += 1
        self._interrupted = True

    async def close(self) -> None:
        """Marks the session closed."""
        self.closed = True
