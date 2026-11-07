import asyncio
from collections import deque
from collections.abc import AsyncIterator

from jarvis.sdk.assistant_text import AssistantText
from jarvis.sdk.run_result import RunResult
from jarvis.sdk.sdk_message import SdkMessage
from jarvis.sdk.text_delta import TextDelta


class FakeSdkSession:
    """Stand-in for `SdkSession` that replays one scripted message list per `ask()` call.

    Each `ask()` records its prompt and yields the next script, one message per loop step. An
    `interrupt()` ends the running `ask()` before its next message.
    """

    def __init__(self, asks: list[list[SdkMessage]]):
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
