import time
from collections.abc import AsyncIterator
from pathlib import Path

from loguru import logger

from jarvis.brain.jarvis_tools import JarvisTools
from jarvis.brain.sentences import Sentences
from jarvis.brain.session_prompt import SessionPrompt
from jarvis.brain.turn_context import TurnContext
from jarvis.config.responder_config import ResponderConfig
from jarvis.contracts import AnswerUnit
from jarvis.sdk import ClaudeGateway
from jarvis.sdk.run_result import RunResult
from jarvis.sdk.sdk_session import SdkSession
from jarvis.sdk.text_delta import TextDelta
from jarvis.sdk.tool_outcome import ToolOutcome
from jarvis.sdk.tool_started import ToolStarted


class ResponderSession:
    """System 1's session of one conversation, with the `jarvis` tools and the read tools.

    With `read_files` on, the session holds `Read`, `Glob` and `Grep` over its folder, and the
    folder-policy hook bounds them. The session runs as role `responder` at the configured effort
    and thinking mode, with the CLI's auto-compaction off. Each query's `UserPromptSubmit` hook
    returns the context set by the latest `stream()` call. `stream()` yields the answer as
    complete sentences. Text before a tool call is spoken as it completes while the query has
    spoken nothing else; text written before a later tool call drops, and the text after the
    last tool call, the answer, is spoken at the end of the query. Each tool outcome logs its
    time since the tool call started.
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
    ):
        self._gateway = gateway
        self._tools = tools
        self._config = config
        self._read_roots = read_roots
        self._deny = deny
        self._settings = settings
        self._cwd = cwd
        self._job_id = job_id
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
            tools=["Read", "Glob", "Grep"] if self._config.read_files else [],
            read_roots=self._read_roots,
            deny=self._deny,
            settings=self._settings,
            prompt_context=self._context,
            partial=True,
            thinking=self._config.thinking,
            auto_compact=False,
        )

    async def stream(self, text: str, context: TurnContext) -> AsyncIterator[AnswerUnit]:
        """Sends `text` with `context` as its per-turn context; yields the answer sentences."""
        self._pending = context.text
        self._cut = False
        answer = Sentences()
        spoken = False
        held: list[str] | None = None
        started_ts = time.monotonic()
        async for message in self._session.ask(text):
            if self._cut:
                continue
            match message:
                case TextDelta():
                    units = answer.feed(message.text)
                    if held is None:
                        for unit in units:
                            yield AnswerUnit(text=unit)
                        spoken |= any(unit.strip() for unit in units)
                    else:
                        held.extend(units)
                case ToolStarted():
                    units = (held or []) + [unit + " " for unit in answer.flush()]
                    if held is None or not spoken:
                        for unit in units:
                            yield AnswerUnit(text=unit)
                        spoken |= any(unit.strip() for unit in units)
                    held = []
                    started_ts = time.monotonic()
                case ToolOutcome():
                    logger.info("Tool answered in {:.2f} s", time.monotonic() - started_ts)
                case RunResult():
                    self.result = message
        if not self._cut:
            for unit in (held or []) + answer.flush():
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
