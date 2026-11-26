import asyncio
from typing import Any

from jarvis.contracts.literals import Effort, Role
from jarvis.sdk.assistant_text import AssistantText
from jarvis.sdk.prompt_echo import PromptEcho
from jarvis.sdk.run_result import RunResult
from jarvis.sdk.sdk_message import SdkMessage
from jarvis.sdk.tool_call import ToolCall
from jarvis.sdk.tool_outcome import ToolOutcome

SESSION_ID = "11111111-1111-4111-8111-111111111111"


def result(text: str | None = "done", **fields: Any) -> RunResult:
    return RunResult(
        session_id=SESSION_ID,
        num_turns=1,
        cost_usd=None,
        stop_reason=None,
        is_error=False,
        result=text,
        **fields,
    )


def query(text: str) -> list[SdkMessage | str]:
    """A script: one assistant text and the result that carries the same text."""
    return [AssistantText(text=text), result(text)]


def tool_query(name: str, text: str) -> list[SdkMessage | str]:
    return [
        ToolCall(name=name, input={"a": 1}, id="t1"),
        ToolOutcome(tool_use_id="t1", text="out", is_error=False),
        AssistantText(text=text),
        result(text),
    ]


HOLD = "hold"
FOLD = "fold"


class FakeAgentSession:
    """A session that serves one scripted query per `send`, in the order sent.

    Each query opens with a `PromptEcho` of its prompt, as the Claude Code process echoes a
    prompt it takes up. A script is a list of messages; `HOLD` keeps the query running until
    `abort()` or `release()`. A script that is the string `FOLD` stands for a prompt the process
    folds into the running turn: its echo arrives at once and the turn's result answers both.
    `abort()` ends the held query with an aborted result, as the Claude Code process does.
    """

    def __init__(self, scripts: list[list[SdkMessage | str] | str]):
        self._scripts = list(scripts)
        self._sent: asyncio.Queue[str] = asyncio.Queue()
        self._stream: asyncio.Queue[SdkMessage | None] = asyncio.Queue()
        self._released = asyncio.Event()
        self._cut = False
        self._worker = asyncio.create_task(self._serve())
        self.prompts: list[str] = []
        self.aborts = 0
        self.closed = False
        self.point: tuple[str, str] | None = None

    async def send(self, prompt: str) -> None:
        """Queues `prompt` for the next script."""
        self.prompts.append(prompt)
        if self._scripts and self._scripts[0] == FOLD:
            self._scripts.pop(0)
            self._stream.put_nowait(PromptEcho(text=prompt))
            return
        self._sent.put_nowait(prompt)

    async def receive(self):
        """Yields the stream until `close()`; an exception put on it is raised."""
        while (message := await self._stream.get()) is not None:
            if isinstance(message, Exception):
                raise message
            yield message

    async def abort(self) -> None:
        """Cuts the held query; its aborted result follows."""
        self.aborts += 1
        self._cut = True
        self._released.set()

    def release(self) -> None:
        """Lets a held query continue."""
        self._released.set()

    async def close(self) -> None:
        """Ends the stream and the worker."""
        self.closed = True
        self._worker.cancel()
        self._stream.put_nowait(None)

    async def _serve(self) -> None:
        while True:
            prompt = await self._sent.get()
            script = self._scripts.pop(0)
            await self._stream.put(PromptEcho(text=prompt))
            for message in script:
                if message == HOLD:
                    await self._released.wait()
                    self._released.clear()
                    cut, self._cut = self._cut, False
                    if cut:
                        await self._stream.put(
                            result(None, subtype="error_during_execution").model_copy(
                                update={"is_error": True}
                            )
                        )
                        break
                    continue
                if isinstance(message, RunResult):
                    self.point = (message.session_id, "u")
                await self._stream.put(message)
                await asyncio.sleep(0)

    def end_stream(self) -> None:
        """Ends the stream as a dying process does."""
        self._stream.put_nowait(None)

    def fail_stream(self, error: Exception) -> None:
        """Raises `error` from `receive()`."""
        self._stream.put_nowait(error)


class FakeAgentGateway:
    """Opens the queued `FakeAgentSession`s and records each open's arguments."""

    def __init__(self):
        self._queue: list[FakeAgentSession] = []
        self.opens: list[dict[str, Any]] = []
        self.sessions: list[FakeAgentSession] = []

    def script(self, *queries: list[SdkMessage | str] | str) -> None:
        """Queues one session that serves `queries` in order."""
        self._queue.append(FakeAgentSession(list(queries)))

    async def open(
        self, role: Role, effort: Effort, job_id: str, **option_kwargs: Any
    ) -> FakeAgentSession:
        """Records the arguments and returns the next queued session."""
        self.opens.append({"role": role, "effort": effort, "job_id": job_id, **option_kwargs})
        session = self._queue.pop(0)
        self.sessions.append(session)
        return session
