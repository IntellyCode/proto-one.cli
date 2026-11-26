import time
from collections.abc import AsyncIterator, Awaitable, Callable
from pathlib import Path

from loguru import logger

from jarvis.brain.jarvis_tools import JarvisTools
from jarvis.brain.sentences import Sentences
from jarvis.brain.session_prompt import SessionPrompt
from jarvis.brain.turn_context import TurnContext
from jarvis.config.responder_config import ResponderConfig
from jarvis.contracts import AnswerUnit
from jarvis.sdk import ClaudeGateway
from jarvis.sdk.read_tools import READ_TOOLS
from jarvis.sdk.run_result import RunResult
from jarvis.sdk.sdk_session import SdkSession
from jarvis.sdk.text_delta import TextDelta
from jarvis.sdk.tool_outcome import ToolOutcome
from jarvis.sdk.tool_started import ToolStarted


class ResponderSession:
    """System 1's session of one conversation, with the `jarvis` tools and the read tools.

    With `read_files` on, the session holds `Read`, `Glob` and `Grep` over its folder, and the
    folder-policy hook bounds them. With `write_roots`, the session writes in those folders under
    `claude.permissions: auto`. With `tool_search` on, the schemas of the `jarvis` tools load on
    demand through `ToolSearch`. `chrome` opens the session with the Claude in Chrome
    integration. The session runs as role `responder` at the configured effort
    and thinking mode, with the CLI's auto-compaction off. Each query's `UserPromptSubmit` hook
    returns the context set by the latest `stream()` call. `stream()` yields the answer as
    complete sentences; the start of a tool call releases the sentence written before it. The
    first text logs its time since the query started, and each tool outcome its time since the
    tool call started. `on_tool` receives the name of each tool call as it starts, after the
    sentence written before it, and `on_tool_done` hears each tool outcome. The session opens
    with replay, `tool_running` reads whether a tool call of the current query sits between its
    start and its outcome, and `append(text)` adds `text` to the query in flight with an empty
    turn context; its reply streams on the running `stream()`.
    `interrupt()` interrupts the running query and drains it to its result; the cut query's
    stream yields no further sentence and ends early. `result` holds the `RunResult` of the
    latest completed query.
    """

    def __init__(
        self,
        gateway: ClaudeGateway,
        tools: JarvisTools,
        config: ResponderConfig,
        read_roots: list[Path],
        deny: list[str],
        settings: Path,
        cwd: Path,
        job_id: str,
        on_tool: Callable[[str], None],
        on_tool_done: Callable[[], None],
        chrome: Callable[[], Awaitable[bool]] | None = None,
        write_roots: list[Path] | None = None,
    ):
        self._gateway = gateway
        self._tools = tools
        self._config = config
        self._read_roots = read_roots
        self._deny = deny
        self._settings = settings
        self._cwd = cwd
        self._job_id = job_id
        self._on_tool = on_tool
        self._on_tool_done = on_tool_done
        self._chrome = chrome
        self._write_roots = write_roots or []
        self._tools_running = 0
        self._pending = ""
        self._cut = False
        self._session: SdkSession
        self.result: RunResult | None = None

    async def open(self, prompt: SessionPrompt):
        """Connects the session with `prompt` as its system prompt."""
        self._session = await self._gateway.open(
            "responder",
            self._config.effort,
            self._job_id,
            system_prompt=prompt.path,
            cwd=self._cwd,
            mcp=self._tools.server(),
            mcp_tools=self._tools.names,
            tools=READ_TOOLS if self._config.read_files else [],
            read_roots=self._read_roots,
            write_roots=self._write_roots,
            writes=bool(self._write_roots),
            chrome=self._chrome,
            tool_search=self._config.tool_search,
            deny=self._deny,
            settings=self._settings,
            prompt_context=self._context,
            partial=True,
            thinking=self._config.thinking,
            auto_compact=False,
            replay=True,
        )

    @property
    def tool_running(self) -> bool:
        """Returns whether a tool call of the current query is between its start and outcome."""
        return self._tools_running > 0

    async def append(self, text: str):
        """Appends `text` to the query in flight; its reply streams on the running `stream()`."""
        self._pending = ""
        await self._session.append(text)

    async def stream(self, text: str, context: TurnContext) -> AsyncIterator[AnswerUnit]:
        """Sends `text` with `context` as its per-turn context; yields the answer sentences."""
        self._pending = context.text
        self._cut = False
        self._tools_running = 0
        answer = Sentences()
        started_ts = asked_ts = time.monotonic()
        first = True
        async for message in self._session.ask(text):
            if self._cut:
                continue
            match message:
                case TextDelta():
                    if first:
                        first = False
                        logger.info(
                            "Responder first token in {:.2f} s", time.monotonic() - asked_ts
                        )
                    for unit in answer.feed(message.text):
                        yield AnswerUnit(text=unit)
                case ToolStarted():
                    for unit in answer.flush():
                        yield AnswerUnit(text=unit + " ")
                    self._tools_running += 1
                    self._on_tool(message.name)
                    started_ts = time.monotonic()
                case ToolOutcome():
                    logger.info("Tool answered in {:.2f} s", time.monotonic() - started_ts)
                    self._tools_running = max(0, self._tools_running - 1)
                    self._on_tool_done()
                case RunResult():
                    self.result = message
                    logger.info(
                        "Responder usage: input {} cache_read {} cache_creation {}",
                        message.input_tokens,
                        message.cache_read_tokens,
                        message.cache_creation_tokens,
                    )
        if self._tools_running:
            self._tools_running = 0
            self._on_tool_done()
        if not self._cut:
            for unit in answer.flush():
                yield AnswerUnit(text=unit)

    async def interrupt(self):
        """Interrupts the running query and drains it."""
        self._cut = True
        await self._session.interrupt()

    async def close(self):
        """Disconnects the session."""
        await self._session.close()

    async def _context(self) -> str:
        return self._pending
