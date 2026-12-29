from collections.abc import Awaitable, Callable
from pathlib import Path

from loguru import logger

from jarvis.agents.agent_folders import AgentFolders
from jarvis.agents.agent_prompt import AgentPrompt
from jarvis.agents.escalate_tool import EscalateTool
from jarvis.config.agents_config import AgentsConfig
from jarvis.contracts import AgentRecord
from jarvis.sdk import ClaudeGateway
from jarvis.sdk.sdk_session import SdkSession
from jarvis.skills.skills import Skills
from jarvis.tools import Access, Act, Tool, Toolset


class AgentOpener:
    """Opens the Claude Code session of an agent.

    The session is `ClaudeGateway.open_agent`'s on the model and effort of the record, in the
    working folder of `AgentFolders` (the run folder, or the legacy folder of a session that sits
    there), with the prompt of `AgentPrompt`, the owner's skills and the `jarvis` server: the
    tools of `mac_tools()` marked for agents, and `escalate`. The folders of `access` are added
    directories, `access` bounds the file tools, and the names of the tools of `mac_tools()` that
    send are denied. With `resume`, the session continues the persisted session of the record.
    """

    def __init__(
        self,
        config: AgentsConfig,
        gateway: ClaudeGateway,
        prompt: AgentPrompt,
        skills: Skills,
        access: Access,
        mac_tools: Callable[[], list[Tool]],
        ask: Callable[[str, str, bool, str], Awaitable[str]],
        folders: AgentFolders,
        settings_dir: Path,
        tool_timeout_s: float,
    ):
        self._config = config
        self._gateway = gateway
        self._prompt = prompt
        self._skills = skills
        self._access = access
        self._mac_tools = mac_tools
        self._ask = ask
        self._folders = folders
        self._settings_dir = settings_dir
        self._tool_timeout_s = tool_timeout_s

    @property
    def cwd(self) -> Path:
        """The run folder, the working folder of every new agent session."""
        return self._folders.cwd

    async def open(self, record: AgentRecord, resume: bool) -> SdkSession:
        """Connects and returns the session of `record`."""
        cwd = self._folders.of(record.session_id) if resume else self._folders.cwd
        cwd.mkdir(parents=True, exist_ok=True)
        tools = Toolset(
            [*self._mac_tools(), EscalateTool(record.agent_id, self._ask).definition],
            self._tool_timeout_s,
        )
        self._skills.log_loaded()
        session = await self._gateway.open_agent(
            f"agent-{record.short_id}",
            model=record.model,
            effort=record.effort,
            system_prompt=self._prompt.file(record),
            cwd=cwd,
            toolset=tools.for_agents(),
            add_dirs=[*self._access.write, *self._access.read],
            tool_search=self._config.tool_search,
            settings=self._settings_dir / f"agent-{record.short_id}.settings.json",
            plugins=self._skills.plugins(),
            fenced_tools=sorted(tools.names(Act.SEND)),
            resume=record.session_id if resume else None,
        )
        logger.info("Agent {} opened on {} at {} effort", record.name, record.model, record.effort)
        return session
