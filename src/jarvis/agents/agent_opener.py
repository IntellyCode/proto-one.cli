from collections.abc import Awaitable, Callable
from pathlib import Path

from loguru import logger

from jarvis.agents.agent_folders import AgentFolders
from jarvis.agents.agent_prompt import AgentPrompt
from jarvis.agents.escalate_tool import EscalateTool
from jarvis.agents.process_rss import ProcessRss
from jarvis.config.agents_config import AgentsConfig
from jarvis.contracts import AgentRecord
from jarvis.sdk import ClaudeGateway
from jarvis.sdk.sdk_session import SdkSession
from jarvis.skills.skills import Skills
from jarvis.tools import Access, Act, Tool, Toolset

SESSION_TOOLS = ["Read", "Glob", "Grep", "WebSearch", "WebFetch"]


class AgentOpener:
    """Opens the Claude Code session of an agent.

    The session runs as role `agent` on the model and effort of the record, in the working folder
    of `AgentFolders` (the run folder, or the legacy folder of a session that sits there), with the
    prompt of `AgentPrompt`, the tools `SESSION_TOOLS`, `ToolSearch` and `Skill` (the owner's
    skills), and the `jarvis` server: the tools of `mac_tools()` marked for agents, and
    `escalate`. The folders of `access` are added directories, `access` bounds the file tools,
    and a `PreToolUse` hook denies the names of the tools of `mac_tools()` that send. The session
    opens with replay, so the CLI echoes each prompt it takes up. With `resume`, the session
    continues the persisted session of the record. The log line of each open names the resident
    size of the process the open added.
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
        self._rss = ProcessRss()

    @property
    def cwd(self) -> Path:
        """The run folder, the working folder of every new agent session."""
        return self._folders.cwd

    async def open(self, record: AgentRecord, resume: bool) -> SdkSession:
        """Connects and returns the session of `record`."""
        before = await self._rss.children()
        cwd = self._folders.of(record.session_id) if resume else self._folders.cwd
        cwd.mkdir(parents=True, exist_ok=True)
        tools = Toolset(
            [*self._mac_tools(), EscalateTool(record.agent_id, self._ask).definition],
            self._tool_timeout_s,
        )
        self._skills.log_loaded()
        session = await self._gateway.open(
            "agent",
            record.effort,
            f"agent-{record.short_id}",
            model=record.model,
            system_prompt=self._prompt.file(record),
            cwd=cwd,
            toolset=tools.for_agents(),
            tools=SESSION_TOOLS,
            add_dirs=[*self._access.write, *self._access.read],
            tool_search=self._config.tool_search,
            settings=self._settings_dir / f"agent-{record.short_id}.settings.json",
            plugins=self._skills.plugins(),
            fenced_tools=sorted(tools.names(Act.SEND)),
            replay=True,
            resume=record.session_id if resume else None,
        )
        added = {pid: rss for pid, rss in (await self._rss.children()).items() if pid not in before}
        logger.info(
            "Agent {} opened on {} at {} effort: {} new process, {:.0f} MiB resident",
            record.name,
            record.model,
            record.effort,
            len(added),
            sum(added.values()) / 1024,
        )
        return session
