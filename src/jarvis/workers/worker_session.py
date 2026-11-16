import asyncio
import contextlib
import time
from collections.abc import Awaitable, Callable
from typing import Any

from loguru import logger

from jarvis.contracts import WorkerStreamKind
from jarvis.sdk.assistant_text import AssistantText
from jarvis.sdk.claude_gateway import ClaudeGateway
from jarvis.sdk.prompt_echo import PromptEcho
from jarvis.sdk.run_result import RunResult
from jarvis.sdk.sdk_session import ConnectionTroubleError, SdkSession
from jarvis.sdk.text_delta import TextDelta
from jarvis.sdk.tool_call import ToolCall
from jarvis.sdk.tool_outcome import ToolOutcome
from jarvis.sdk.usage_paused_error import UsagePausedError
from jarvis.workers.result_line import ResultLine
from jarvis.workers.session_lost_error import SessionLostError
from jarvis.workers.step_line import StepLine
from jarvis.workers.worker_options import WorkerOptions


class WorkerSession:
    """One task's persisted Claude session: opened, run in rounds, idle, closed, reopened.

    `open()` connects with persistence on every time: with the task's `session_id` the first
    time, and with `resume=session_id` once the session has run before, so every round is saved
    to disk. `run(prompt, inbox)` sends a new round and returns the round's
    final text, its final result and every result it produced; a second call while a round
    runs raises `RuntimeError`. The round keeps `inbox`, and `flush()` sends each message
    waiting in it as its own query while the round is live, through `view` when it is set; a
    message that arrives outside a round waits in the inbox and the next round sends it. The
    reader counts each `PromptEcho` the CLI streams as one query taken up, so a query the CLI
    folds into the running turn ends the round at that turn's one result, and a query it runs as
    its own turn ends the round at that turn's result. Each query goes to `on_stream` as it is
    sent, and each text block, each tool call as its step line and each tool result in its
    compact form (`ResultLine`) goes there as the reader receives it, with its kind, its error
    mark and the id of the sub-agent it belongs to (`None` for the worker's own). A call of the
    `Agent` tool streams as kind `agent` with the sub-agent's description, and the sub-agent's
    own calls, results and text stream with that call's id; the round's final text holds the
    worker's own text. Every message stamps `last_activity`. The owner may replace `on_stream`;
    the reader calls the current one. `interrupt()` cuts the round in flight, and `cut`
    reports it after `run` returns. `close()` disconnects and leaves the session on disk. `busy`
    is true while a round runs or a question waits. `options` returns the options the session
    opened with.
    """

    def __init__(
        self,
        gateway: ClaudeGateway,
        options: WorkerOptions,
        session_id: str,
        on_stream: Callable[[WorkerStreamKind, str, bool, str | None], None],
        clock: Callable[[], float] = time.time,
    ):
        self._gateway = gateway
        self._options = options
        self.session_id = session_id
        self.on_stream = on_stream
        self._clock = clock
        self._session: SdkSession | None = None
        self._reader: asyncio.Task[None] | None = None
        self._round: asyncio.Future[tuple[str, RunResult, list[RunResult]]] | None = None
        self._inbox: list[str] = []
        self._live = False
        self._results: list[RunResult] = []
        self._parts: list[str] = []
        self._sent = 0
        self._taken = 0
        self._calls: dict[str, str] = {}
        self._cut = False
        self._running = 0
        self._questions = 0
        self.last_activity = clock()
        self.opened = False
        self.started = False
        self.view: Callable[[str], Awaitable[str | list[dict[str, Any]]]] | None = None

    @property
    def busy(self) -> bool:
        """Returns whether a round runs or a question waits."""
        return self._running > 0 or self._questions > 0

    @property
    def cut(self) -> bool:
        """Returns whether `interrupt()` cut the latest round."""
        return self._cut

    @property
    def questions(self) -> int:
        """Returns the number of questions waiting."""
        return self._questions

    @questions.setter
    def questions(self, value: int):
        self._questions = value

    @property
    def options(self) -> WorkerOptions:
        """Returns the options the session opened with."""
        return self._options

    async def open(self) -> None:
        """Connects the client; the first open creates the session, a later one resumes it.

        A resume that fails raises `SessionLostError`, with the failure as its cause; a usage
        pause raises `UsagePausedError`.
        """
        if self.opened:
            return
        extra: dict[str, Any] = {"replay": True, "persist": True}
        if self.started:
            extra["resume"] = self.session_id
        else:
            extra["session_id"] = self.session_id
        try:
            self._session = await self._gateway.open(
                "worker",
                self._options.effort,
                self._options.job_id,
                **self._options.model_dump(exclude={"effort", "job_id"}),
                **extra,
            )
        except UsagePausedError:
            raise
        except Exception as error:
            if not self.started:
                raise
            raise SessionLostError(self.session_id) from error
        self.opened = True
        self.started = True

    async def run(
        self, prompt: str | list[dict[str, Any]], inbox: list[str]
    ) -> tuple[str, RunResult, list[RunResult]]:
        """Sends `prompt`, text or content blocks, as a new round and keeps `inbox` as its inbox.

        Returns the round's final text, its final result and every result the round produced.
        """
        if self._round is not None:
            raise RuntimeError("A round is running")
        round_ = asyncio.get_running_loop().create_future()
        self._round = round_
        self._inbox = inbox
        self._live = False
        self._sent = 1
        self._taken = 0
        self._results = []
        self._parts = []
        self._cut = False
        self._running += 1
        try:
            await self.open()
            if self._reader is None:
                self._reader = asyncio.create_task(self._read())
            await self._session.send(prompt)
            self.on_stream("prompt", _prompt_text(prompt), False, None)
            self._live = True
            await self.flush()
            return await round_
        finally:
            self._live = False
            self._round = None
            self._inbox = []
            self._running -= 1

    async def flush(self) -> None:
        """Sends every message waiting in the round's inbox when the round is live."""
        while self._live and self._inbox:
            text = self._inbox.pop(0)
            self._sent += 1
            prompt = f"[Lead] {text}"
            sent = prompt if self.view is None else await self.view(prompt)
            await self._session.send(sent)
            self.on_stream("prompt", _prompt_text(sent), False, None)

    async def interrupt(self) -> None:
        """Interrupts the round in flight and marks it cut."""
        if self._session is None:
            return
        self._cut = True
        await self._session.abort()

    async def close(self) -> None:
        """Disconnects the client and leaves the session on disk."""
        if self._reader is not None:
            self._reader.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._reader
            self._reader = None
        if self._session is not None:
            await self._session.close()
            self._session = None
        self.opened = False

    async def _read(self) -> None:
        try:
            async for message in self._session.receive():
                self.last_activity = self._clock()
                match message:
                    case PromptEcho():
                        self._taken += 1
                    case ToolCall(name="Agent" | "Task"):
                        self._calls[message.id] = message.name
                        self.on_stream("agent", _description(message), False, message.id)
                    case ToolCall():
                        self._calls[message.id] = message.name
                        self.on_stream("call", StepLine.of(message), False, message.agent)
                    case ToolOutcome():
                        name = self._calls.pop(message.tool_use_id, "tool")
                        self.on_stream(
                            "result",
                            ResultLine.of(name, message),
                            message.is_error,
                            message.agent,
                        )
                    case AssistantText():
                        if message.agent is None:
                            self._text(message)
                        self.on_stream("text", message.text, False, message.agent)
                    case TextDelta():
                        self._text(message)
                    case RunResult():
                        self._resolve(message)
            self._fail(ConnectionTroubleError("The Claude message stream ended"))
        except asyncio.CancelledError:
            self._fail(asyncio.CancelledError())
            raise
        except Exception as error:
            logger.exception("Task session {} failed", self.session_id)
            self._fail(error)
        finally:
            self._reader = None

    def _text(self, message: AssistantText | TextDelta) -> None:
        if self._round is None:
            self._drop(message)
            return
        self._parts.append(message.text)

    def _resolve(self, result: RunResult) -> None:
        if self._round is None:
            self._drop(result)
            return
        self._results.append(result)
        if self._taken < self._sent:
            self._parts.clear()
            return
        self._live = False
        round_, self._round = self._round, None
        if not round_.done():
            round_.set_result(("".join(self._parts), result, self._results))

    def _drop(self, message: object) -> None:
        logger.warning(
            "Task {} streamed {} after its round ended",
            self.session_id,
            type(message).__name__,
        )

    def _fail(self, error: BaseException) -> None:
        self._live = False
        round_, self._round = self._round, None
        if round_ is not None and not round_.done():
            round_.set_exception(error)
        self._parts.clear()


def _prompt_text(prompt: str | list[dict[str, Any]]) -> str:
    if isinstance(prompt, str):
        return prompt
    return next((block["text"] for block in prompt if block.get("type") == "text"), "")


def _description(call: ToolCall) -> str:
    return call.input.get("description") or call.input.get("subagent_type") or "sub-agent"
