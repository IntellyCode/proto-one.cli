import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from pathlib import Path
from typing import Any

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
from jarvis.sdk.session_files import SessionFiles
from jarvis.sdk.text_delta import TextDelta
from jarvis.sdk.thinking_delta import ThinkingDelta
from jarvis.sdk.thinking_started import ThinkingStarted
from jarvis.sdk.tool_call import ToolCall
from jarvis.sdk.tool_outcome import ToolOutcome
from jarvis.sdk.tool_started import ToolStarted

JARVIS_PREFIX = "mcp__jarvis__"


class ResponderSession:
    """System 1's session of one conversation, with the `jarvis` tools and the read tools.

    With `read_files` on, the session holds `Read`, `Glob` and `Grep` over its folder, and the
    folder-policy hook bounds them. Under `claude.permissions: auto` the session holds the Claude
    Code default tools beside them (the factory excludes `Agent` and the background-task tools, and
    the agent tools of `jarvis` hold long work); `plugins` give the session the owner's skills,
    and the config's `mcp_servers` are the external MCP servers served beside `jarvis`. With
    `write_roots`, the session writes in those folders under `claude.permissions: auto`. With
    `tool_search` on, the schemas of the `jarvis` tools load on demand through `ToolSearch`.
    `chrome` opens the session with the Claude in Chrome integration. The session runs as role
    `responder` at the configured effort and thinking mode, with the CLI's auto-compaction off.
    Each query's `UserPromptSubmit` hook returns the context set by the latest `stream()` call.
    `stream()` yields the answer as complete sentences; the start of a tool call releases the
    sentence written before it. The first text logs its time since the query started, and each tool
    outcome its time since the tool call started. `on_tool` receives the name of each tool call
    as it starts, after the sentence written before it, and `on_tool_done` hears each tool
    outcome. `on_action` receives the name, input and result of each built-in tool call System 1
    makes (the `jarvis` tools report through `JarvisTools`). `on_call` receives each tool call of
    the main thread as it is issued, and `on_outcome` its outcome, also after `interrupt()`; a
    call still open when the stream ends reaches `on_outcome` as an `Interrupted` error.
    `on_text` hears the first text of each assistant step, at the start of a query and after each
    tool outcome, before the sentence that text forms leaves `stream()`. `on_received` fires once
    per query, at its first thinking, text or tool event, before any sentence of that query leaves
    `stream()`. The session opens with replay, and `tool_running` reads whether a tool call of
    the current query sits between its start and its outcome. `interrupt()` interrupts the running
    query and drains it to its result; the cut query's stream yields no further sentence and
    ends early. `append(text)` sends `text` into the running query, where it joins the turn at
    the next tool result or runs as the turn after it. `result` holds the `RunResult` of the
    latest completed query.

    `point` is the latest transcript point of the session, a session id and a message uuid, and
    `fork(point)` opens a second session with the same settings whose history is this one's up
    to `point`, under a new session id; a fork's `point` is the point it resumed at until it reads
    a message of its own, and `owns_point` reads whether `point` names the session's own id.
    `session_id` is the id the session's transcript carries, assigned at
    construction. `close()` ends the process and leaves the transcript; `discard()` closes the
    session and deletes its transcript, and `delete_transcript()` deletes it alone.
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
        on_text: Callable[[], None],
        on_action: Callable[[str, dict[str, Any], str], None],
        on_call: Callable[[ToolCall], None],
        on_outcome: Callable[[ToolOutcome], None],
        on_received: Callable[[], None],
        plugins: list[Path],
        chrome: Callable[[], Awaitable[bool]] | None = None,
        write_roots: list[Path] | None = None,
        files: SessionFiles | None = None,
    ):
        self._files = files or SessionFiles(cwd)
        self.session_id = str(uuid.uuid4())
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
        self._on_text = on_text
        self._on_action = on_action
        self._on_call = on_call
        self._on_outcome = on_outcome
        self._on_received = on_received
        self._open: dict[str, ToolCall] = {}
        self._calls: dict[str, ToolCall] = {}
        self._plugins = plugins
        self._chrome = chrome
        self._write_roots = write_roots or []
        self._tools_running = 0
        self._pending = ""
        self._cut = False
        self._session: SdkSession
        self._prompt: SessionPrompt
        self._rewind: tuple[str, str] | None = None
        self.result: RunResult | None = None

    async def open(self, prompt: SessionPrompt, rewind: tuple[str, str] | None = None):
        """Connects the session with `prompt` as its system prompt.

        With `rewind`, the session resumes the history of that session id up to that message
        uuid, under a new session id. Each open logs the jarvis tools the permission classifier
        judges.
        """
        self._prompt = prompt
        self._rewind = rewind
        judged = self._tools.judged
        logger.info(
            "Responder session open: session={} effort={} judged={}",
            self.session_id,
            self._config.effort,
            len(judged),
        )
        logger.debug("Responder session judged tools: {}", ", ".join(judged) or "none")
        self._session = await self._gateway.open(
            "responder",
            self._config.effort,
            self._job_id,
            system_prompt=prompt.path,
            cwd=self._cwd,
            mcp=self._tools.server(),
            mcp_tools=self._tools.names,
            judged_tools=self._tools.judged,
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
            mcp_servers=self._config.mcp_servers,
            plugins=self._plugins,
            rewind=rewind,
            session_id=self.session_id,
        )

    async def fork(self, point: tuple[str, str]) -> "ResponderSession":
        """Opens and returns a session with this one's settings and its history up to `point`."""
        session = ResponderSession(
            self._gateway,
            self._tools,
            self._config,
            self._read_roots,
            self._deny,
            self._settings,
            self._cwd,
            self._job_id,
            self._on_tool,
            self._on_tool_done,
            self._on_text,
            self._on_action,
            self._on_call,
            self._on_outcome,
            self._on_received,
            self._plugins,
            chrome=self._chrome,
            write_roots=self._write_roots,
            files=self._files,
        )
        await session.open(self._prompt, point)
        return session

    @property
    def point(self) -> tuple[str, str] | None:
        """Returns the session id and uuid of the latest transcript point."""
        return self._session.point or self._rewind

    @property
    def owns_point(self) -> bool:
        """Returns whether `point` names this session's own transcript."""
        point = self._session.point
        return point is not None and point[0] == self.session_id

    @property
    def tool_running(self) -> bool:
        """Returns whether a tool call of the current query is between its start and outcome."""
        return self._tools_running > 0

    async def stream(self, text: str, context: TurnContext) -> AsyncIterator[AnswerUnit]:
        """Sends `text` with `context` as its per-turn context; yields the answer sentences."""
        self._pending = context.text
        self._cut = False
        self._tools_running = 0
        self._released = 0
        self._calls.clear()
        answer = Sentences()
        started_ts = asked_ts = time.monotonic()
        first = True
        first_event = True
        first_thinking = True
        stepping = True
        received = False
        try:
            async for message in self._session.ask(text):
                if first_event:
                    first_event = False
                    logger.debug(
                        "Responder first event: session={} took_s={:.2f}",
                        self.session_id,
                        time.monotonic() - asked_ts,
                    )
                if isinstance(message, ToolOutcome):
                    self._answered(message)
                if self._cut:
                    continue
                if not received and isinstance(message, ThinkingStarted | TextDelta | ToolStarted):
                    received = True
                    self._on_received()
                match message:
                    case ThinkingDelta():
                        if first_thinking:
                            first_thinking = False
                            logger.debug(
                                "Responder first thinking: session={} took_s={:.2f}",
                                self.session_id,
                                time.monotonic() - asked_ts,
                            )
                    case TextDelta():
                        if stepping and message.text:
                            stepping = False
                            self._on_text()
                        if first:
                            first = False
                            logger.debug(
                                "Responder first token: session={} took_s={:.2f}",
                                self.session_id,
                                time.monotonic() - asked_ts,
                            )
                        for unit in answer.feed(message.text):
                            yield self._unit(unit)
                    case ToolStarted():
                        for unit in answer.flush():
                            yield self._unit(unit + " ")
                        self._tools_running += 1
                        self._on_tool(message.name)
                        started_ts = time.monotonic()
                    case ToolCall(agent=None):
                        self._open[message.id] = message
                        self._on_call(message)
                        if not message.name.startswith(JARVIS_PREFIX):
                            self._calls[message.id] = message
                    case ToolOutcome():
                        call = self._calls.pop(message.tool_use_id, None)
                        if call is not None:
                            self._on_action(call.name, call.input, message.text)
                        logger.debug(
                            "Tool answered: session={} tool_use={} failed={} took_s={:.2f}",
                            self.session_id,
                            message.tool_use_id,
                            message.is_error,
                            time.monotonic() - started_ts,
                        )
                        self._tools_running = max(0, self._tools_running - 1)
                        stepping = True
                        self._on_tool_done()
                    case RunResult():
                        self.result = message
                        logger.debug(
                            "Responder usage: session={} input={} output={} cache_read={} "
                            "cache_creation={} context={} cost_usd={}",
                            self.session_id,
                            message.input_tokens,
                            message.output_tokens,
                            message.cache_read_tokens,
                            message.cache_creation_tokens,
                            message.context_tokens,
                            message.cost_usd,
                        )
        finally:
            for call in list(self._open.values()):
                self._answered(
                    ToolOutcome(tool_use_id=call.id, text="Interrupted", is_error=True)
                )
        if self._tools_running:
            self._tools_running = 0
            self._on_tool_done()
        if not self._cut:
            for unit in answer.flush():
                yield self._unit(unit)

    def _unit(self, text: str) -> AnswerUnit:
        """Returns the next answer sentence of the running query, logging its release."""
        index = self._released
        self._released += 1
        logger.debug(
            "Sentence released: session={} index={} chars={}",
            self.session_id,
            index,
            len(text),
        )
        return AnswerUnit(text=text)

    async def append(self, text: str):
        """Sends `text` into the running query."""
        self._pending = ""
        await self._session.append(text)

    async def interrupt(self):
        """Interrupts the running query and drains it."""
        self._cut = True
        await self._session.interrupt()

    async def close(self):
        """Disconnects the session."""
        await self._session.close()

    async def discard(self):
        """Disconnects the session and deletes its transcript."""
        try:
            await self.close()
        finally:
            self.delete_transcript()

    def delete_transcript(self):
        """Deletes the session's transcript."""
        self._files.delete(self.session_id)

    def _answered(self, outcome: ToolOutcome):
        if outcome.agent is None and self._open.pop(outcome.tool_use_id, None) is not None:
            self._on_outcome(outcome)

    async def _context(self) -> str:
        return self._pending
