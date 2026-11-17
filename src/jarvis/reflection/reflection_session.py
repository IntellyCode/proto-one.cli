import asyncio
from collections.abc import Awaitable, Callable
from pathlib import Path

from loguru import logger

from jarvis.config.reflection_config import ReflectionConfig
from jarvis.contracts import HandoverState
from jarvis.ids import new_id
from jarvis.reflection.reflection_prompt import ReflectionPrompt
from jarvis.reflection.reflection_tools import ReflectionTools
from jarvis.sdk import ClaudeGateway
from jarvis.sdk.read_tools import READ_TOOLS
from jarvis.sdk.rolling_handover import RollingHandover
from jarvis.sdk.run_result import RunResult
from jarvis.sdk.sdk_session import ConnectionTroubleError, SdkSession
from jarvis.sdk.usage_paused_error import UsagePausedError


class ReflectionSession:
    """System 2's Opus session of one conversation, with the `jarvis` reflection tools.

    The session runs as role `reflect` at the configured effort, with adaptive thinking, `Read`,
    `Glob` and `Grep` over the folder `wiki_dir`, the credential deny rules of `settings`, and the
    CLI's auto-compaction off. It opens on the first `think()` of a conversation. `think()` sends
    one message and waits for the pass to end. The history holds each message sent and each line
    added through `note()`.
    `RollingHandover` describes the handover at `handover_at` and `force_at`. A query that meets a
    usage limit or a connection failure drops the session and raises, and the next `think()` opens
    a fresh session seeded with the summary and the most recent `carry_verbatim` lines.
    `rotate()` ends the conversation's session and history.
    """

    def __init__(
        self,
        gateway: ClaudeGateway,
        config: ReflectionConfig,
        tools: ReflectionTools,
        prompt: ReflectionPrompt,
        wiki_dir: Path,
        summarise: Callable[[str | None, list[str], str], Awaitable[str | None]],
        deny: list[str],
        settings: Path,
    ):
        self._gateway = gateway
        self._config = config
        self._tools = tools
        self._prompt = prompt
        self._wiki_dir = wiki_dir
        self._deny = deny
        self._settings = settings
        self._lock = asyncio.Lock()
        self._opening = asyncio.Lock()
        self._handover: RollingHandover[SdkSession, None] = RollingHandover(
            handover_at=config.handover_at,
            force_at=config.force_at,
            carry_verbatim=config.carry_verbatim,
            summarise=summarise,
            open_session=self._connect,
            close=lambda session: session.close(),
            lock=self._lock,
            label="Reflection",
        )

    async def think(self, message: str) -> RunResult | None:
        """Sends `message`, waits for the pass to end and returns its result.

        Raises:
            UsagePausedError: Usage is spent; the session closes.
            ConnectionTroubleError: Claude is unreachable; the session closes.
        """
        result: RunResult | None = None
        async with self._lock:
            session = await self._connected()
            try:
                async for item in session.ask(message):
                    if isinstance(item, RunResult):
                        result = item
            except (UsagePausedError, ConnectionTroubleError):
                await self._drop(session)
                raise
        self._handover.lines.append(message)
        self._handover.watch(None if result is None else result.context_tokens)
        return result

    def note(self, line: str):
        """Adds `line` to the history."""
        self._handover.lines.append(line)

    async def rotate(self):
        """Closes the session and clears its history for the next conversation."""
        await self._handover.close()
        self._handover.clear()

    async def close(self):
        """Stops a running handover and disconnects the session."""
        await self._handover.close()

    def snapshot(self) -> HandoverState:
        """Returns the summary and the lines of the history."""
        return HandoverState(
            summary=self._handover.summary, lines=list(self._handover.lines), pending=[]
        )

    def restore(self, state: HandoverState):
        """Sets the summary and the lines of the history from `state`."""
        self._handover.restore(state.summary, state.lines)

    async def _connected(self) -> SdkSession:
        async with self._opening:
            session = self._handover.session
            if session is None:
                session, job_id, _ = await self._connect(
                    self._handover.summary, self._handover.carried()
                )
                self._handover.attach(session, job_id)
        return session

    async def _connect(
        self, summary: str | None, carried: list[str]
    ) -> tuple[SdkSession, str, None]:
        job_id = new_id("reflect")
        session = await self._gateway.open(
            "reflect",
            self._config.effort,
            job_id,
            system_prompt=await self._prompt.write(job_id, summary, carried),
            cwd=self._wiki_dir,
            mcp=self._tools.server(),
            mcp_tools=self._tools.names,
            tools=READ_TOOLS,
            read_roots=[self._wiki_dir],
            deny=self._deny,
            settings=self._settings,
            thinking="adaptive",
            auto_compact=False,
        )
        return session, job_id, None

    async def _drop(self, session: SdkSession):
        if self._handover.session is session:
            self._handover.detach()
        try:
            await session.close()
        except Exception:
            logger.exception("Reflection session close after a failed query failed")
