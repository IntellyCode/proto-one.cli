from collections.abc import AsyncIterator
from pathlib import Path

from jarvis.brain.jarvis_tools import JarvisTools
from jarvis.brain.sentences import Sentences
from jarvis.brain.session_prompt import SessionPrompt
from jarvis.brain.turn_context import TurnContext
from jarvis.config.responder_config import ResponderConfig
from jarvis.contracts import AnswerUnit, MindEvent, ThinkingParagraph
from jarvis.sdk import ClaudeGateway
from jarvis.sdk.run_result import RunResult
from jarvis.sdk.sdk_session import SdkSession
from jarvis.sdk.text_delta import TextDelta
from jarvis.sdk.thinking_delta import ThinkingDelta
from jarvis.sdk.thinking_started import ThinkingStarted


class ResponderSession:
    """The mind's session of one conversation, with the `jarvis` tools.

    The session runs as role `responder` at the configured effort and thinking mode, with the
    CLI's auto-compaction off. Each query's `UserPromptSubmit` hook returns the context set by the
    latest `stream()` call. `stream()` yields the answer as complete sentences and the thinking as
    paragraphs. `result` holds the `RunResult` of the latest completed query.
    """

    def __init__(
        self,
        gateway: ClaudeGateway,
        tools: JarvisTools,
        config: ResponderConfig,
        cwd: Path,
        job_id: str,
    ):
        self._gateway = gateway
        self._tools = tools
        self._config = config
        self._cwd = cwd
        self._job_id = job_id
        self._pending = ""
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
            max_turns=self._config.max_turns,
            mcp=self._tools.server(),
            mcp_tools=self._tools.names,
            prompt_context=self._context,
            partial=True,
            thinking=self._config.thinking,
            auto_compact=False,
        )

    async def stream(self, text: str, context: TurnContext) -> AsyncIterator[MindEvent]:
        """Sends `text` with `context` as its per-turn context; yields sentences and paragraphs."""
        self._pending = context.text
        answer, thinking = Sentences(), Sentences()
        async for message in self._session.ask(text):
            match message:
                case ThinkingStarted():
                    for paragraph in thinking.flush():
                        yield ThinkingParagraph(text=paragraph)
                case ThinkingDelta():
                    for paragraph in thinking.feed(message.text):
                        yield ThinkingParagraph(text=paragraph)
                case TextDelta():
                    for unit in answer.feed(message.text):
                        yield AnswerUnit(text=unit)
                case RunResult():
                    self.result = message
        for paragraph in thinking.flush():
            yield ThinkingParagraph(text=paragraph)
        for unit in answer.flush():
            yield AnswerUnit(text=unit)

    async def interrupt(self):
        """Interrupts the running query and drains it."""
        await self._session.interrupt()

    async def close(self):
        """Disconnects the session."""
        await self._session.close()

    async def _context(self) -> str:
        return self._pending
