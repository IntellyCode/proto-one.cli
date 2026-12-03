from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from claude_agent_sdk import SdkMcpTool, create_sdk_mcp_server
from loguru import logger

from jarvis.agents.agent_folders import AgentFolders
from jarvis.agents.agent_prompt import AgentPrompt
from jarvis.agents.escalate_tool import EscalateTool
from jarvis.agents.process_rss import ProcessRss
from jarvis.config.agents_config import AgentsConfig
from jarvis.contracts import AgentRecord
from jarvis.mac.send_approval import SEND_TOOLS
from jarvis.sdk import ClaudeGateway
from jarvis.sdk.sdk_session import SdkSession
from jarvis.sdk.worker_policy import WorkerPolicy
from jarvis.skills.skills import Skills

SESSION_TOOLS = ["Read", "Glob", "Grep", "WebSearch", "WebFetch", "Bash"]
JARVIS_TOOLS = frozenset(
    {
        "safari_open",
        "safari_read",
        "safari_links",
        "safari_find",
        "safari_navigate",
        "safari_scroll",
        "safari_tabs",
        "safari_close_tab",
        "safari_bookmarks",
        "mail_search",
        "mail_read",
        "mail_check",
        "mail_unread",
        "mail_accounts",
        "mail_mailboxes",
        "mail_list",
        "mail_thread",
        "calendar_events",
        "calendar_calendars",
        "reminders_lists",
        "reminders_completed",
        "books_search",
        "books_read",
        "books_contents",
        "books_highlights",
        "whatsapp_chats",
    }
)


class AgentOpener:
    """Opens the Claude Code session of an agent.

    The session runs as role `agent` on the model and effort of the record, in the working folder
    of `AgentFolders` (the run folder, or the legacy folder of a session that sits there), with the
    prompt of `AgentPrompt`, the tools `SESSION_TOOLS`, `ToolSearch` and `Skill` (the owner's
    skills), and the `jarvis` server: the tools of `mac_tools()` named in `JARVIS_TOOLS`, and
    `escalate`. The roots (Jarvis's root and workspace) are added directories, the folder-policy
    hook bounds the file tools to the roots and the policy's deny list, and a `PreToolUse` hook
    denies the names in `SEND_TOOLS`. The agent holds `Write`, `Edit` and `NotebookEdit` inside
    `write_roots` (Jarvis's root and workspace under `auto`, none under `safe`). The session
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
        policy: WorkerPolicy,
        mac_tools: Callable[[], list[SdkMcpTool[Any]]],
        ask: Callable[[str, str, bool, str], Awaitable[str]],
        folders: AgentFolders,
        roots: list[Path],
        write_roots: list[Path],
    ):
        self._config = config
        self._gateway = gateway
        self._prompt = prompt
        self._skills = skills
        self._policy = policy
        self._mac_tools = mac_tools
        self._ask = ask
        self._folders = folders
        self._roots = roots
        self._write_roots = write_roots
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
        tools = [
            *(tool for tool in self._mac_tools() if tool.name in JARVIS_TOOLS),
            EscalateTool(record.agent_id, self._ask).definition,
        ]
        self._skills.log_loaded()
        session = await self._gateway.open(
            "agent",
            record.effort,
            f"agent-{record.short_id}",
            model=record.model,
            system_prompt=self._prompt.file(record),
            cwd=cwd,
            mcp=create_sdk_mcp_server("jarvis", tools=tools),
            mcp_tools=[tool.name for tool in tools],
            tools=SESSION_TOOLS,
            read_roots=self._roots,
            write_roots=self._write_roots,
            writes=bool(self._write_roots),
            add_dirs=self._roots,
            tool_search=self._config.tool_search,
            deny=self._policy.deny(),
            settings=self._policy.write(f"agent-{record.short_id}"),
            plugins=self._skills.plugins(),
            fenced_tools=sorted(SEND_TOOLS),
            replay=True,
            resume=record.session_id if resume else None,
        )
        added = {
            pid: rss for pid, rss in (await self._rss.children()).items() if pid not in before
        }
        logger.info(
            "Agent {} opened on {} at {} effort: {} new process, {:.0f} MiB resident",
            record.name,
            record.model,
            record.effort,
            len(added),
            sum(added.values()) / 1024,
        )
        return session
