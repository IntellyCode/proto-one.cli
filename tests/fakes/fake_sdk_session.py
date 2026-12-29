import asyncio
from collections import deque
from collections.abc import AsyncIterator, Callable

from jarvis.sdk.assistant_text import AssistantText
from jarvis.sdk.prompt_echo import PromptEcho
from jarvis.sdk.run_result import RunResult
from jarvis.sdk.sdk_message import SdkMessage
from jarvis.sdk.sdk_step import SdkStep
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


class Pause:
    """A script entry that holds the stream until a test sets `release`."""

    def __init__(self, release: asyncio.Event):
        self.release = release


class CallTool:
    """A script entry for a tool call that runs at once.

    It yields `ToolStarted`, then the call and its outcome. With a `uuid`, the outcome sets the
    session's `point` to it, as a tool-result message completes a step.
    """

    def __init__(
        self,
        name: str,
        input: dict | None = None,
        result: str = "done",
        id: str = "t",
        uuid: str | None = None,
    ):
        self.name = name
        self.input = input or {}
        self.result = result
        self.id = id
        self.uuid = uuid


class SlowTool(CallTool):
    """A script entry for a tool call that runs until a test sets `release`.

    It yields `ToolStarted` and the call, waits for `release`, then yields the outcome. An
    interrupt during the wait yields a failed outcome that the owner did not want the call and
    ends the query.
    """

    def __init__(
        self,
        name: str,
        release: asyncio.Event,
        input: dict | None = None,
        result: str = "done",
        id: str = "t",
        uuid: str | None = None,
    ):
        super().__init__(name, input, result, id, uuid)
        self.release = release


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
    ends the running query before its next message. A `CallTool` entry yields its call and outcome
    at once. A script that ends in `Hold` streams empty deltas until the session is interrupted. A
    `Fail` script entry ends the feed and raises its error from `receive()`. Each `RunResult` an
    `ask()` yields sets `point` to its session id and the query's number, a `CallTool` with a
    `uuid` sets it to that uuid, and `keep_prompt()` sets it to the query's prompt echo while no
    step has completed in the query. `steps` lists a `SdkStep` for each time every issued call
    has answered (at a `CallTool` uuid, or `auto-<n>`) and for each `RunResult`, with the calls
    answered up to it; the calls of an ask's `injected` lines come first, and `keep_prompt()`
    puts the prompt echo first. A
    `SlowTool` entry waits for its `release` event between its call and its outcome.
    """

    def __init__(
        self,
        asks: list[list[SdkMessage | Hold | Fail | RunTool | CallTool]],
    ):
        self._asks = deque(asks)
        self._scripts: asyncio.Queue = asyncio.Queue()
        self._stream: asyncio.Queue[SdkMessage | None] = asyncio.Queue()
        self._feeder: asyncio.Task | None = None
        self._error: Exception | None = None
        self.prompts: list[str] = []
        self.injected: list[list[dict] | None] = []
        self.interrupts = 0
        self.closed = False
        self._interrupted = asyncio.Event()
        self.point: tuple[str, str] | None = None
        self.steps: list[SdkStep] = []
        self.kept = 0
        self._echo: tuple[str, str] | None = None
        self._prompt: tuple[str, str] | None = None
        self._done: list[str] = []
        self._issued: set[str] = set()

    async def ask(
        self, prompt: str, injected: list[dict] | None = None
    ) -> AsyncIterator[SdkMessage]:
        """Records `prompt` and its `injected` lines and yields the next scripted message list."""
        self.prompts.append(prompt)
        self.injected.append(injected)
        self._interrupted.clear()
        self._echo = self._prompt = ("fake", f"echo-{len(self.prompts)}")
        self.steps = []
        self._issued = set()
        self._done = [
            block["id"]
            for line in injected or []
            for block in line["message"]["content"]
            if block["type"] == "tool_use"
        ]
        for message in self._asks.popleft():
            if isinstance(message, Fail):
                raise message.error
            if isinstance(message, RunTool):
                await message.handler(message.input)
                yield ToolCall(name=message.name, input=message.input)
                continue
            if isinstance(message, Pause):
                await message.release.wait()
                continue
            if isinstance(message, CallTool):
                yield ToolStarted(name=message.name)
                self._issued.add(message.id)
                yield ToolCall(name=message.name, input=message.input, id=message.id)
                if isinstance(message, SlowTool):
                    while not message.release.is_set() and not self._interrupted.is_set():
                        await asyncio.sleep(0.005)
                    if self._interrupted.is_set():
                        yield ToolOutcome(
                            tool_use_id=message.id,
                            text="The user doesn't want to proceed with this tool use.",
                            is_error=True,
                        )
                        return
                if message.uuid is not None:
                    self.point, self._echo = ("fake", message.uuid), None
                self._answered(message.id, message.uuid)
                yield ToolOutcome(tool_use_id=message.id, text=message.result, is_error=False)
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
            if isinstance(message, ToolCall) and message.id:
                self._issued.add(message.id)
            if isinstance(message, ToolOutcome):
                self._answered(message.tool_use_id, None)
            if isinstance(message, RunResult):
                self.point = (message.session_id, f"query-{len(self.prompts)}")
                self._echo = None
                self.steps.append(SdkStep(point=self.point, tool_use_ids=tuple(self._done)))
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

    def keep_prompt(self) -> None:
        """Puts the prompt echo first in `steps`; with no step completed it is the point."""
        self.kept += 1
        if self._prompt is None:
            return
        entry = SdkStep(point=self._prompt)
        if not self.steps or self.steps[0] != entry:
            self.steps.insert(0, entry)
        if len(self.steps) == 1:
            self.point = entry.point
        self._echo = None

    def _answered(self, call_id: str, uuid: str | None) -> None:
        """Records the answer of `call_id`; the last open call answered completes a step."""
        self._done.append(call_id)
        self._issued.discard(call_id)
        if not self._issued:
            auto = f"auto-{len(self.steps)}"
            self.steps.append(SdkStep(point=("fake", uuid or auto), tool_use_ids=tuple(self._done)))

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
