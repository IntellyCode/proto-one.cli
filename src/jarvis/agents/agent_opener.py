from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from claude_agent_sdk import SdkMcpTool, create_sdk_mcp_server
from loguru import logger

from jarvis.agents.agent_prompt import AgentPrompt
from jarvis.agents.escalate_tool import EscalateTool
from jarvis.agents.process_rss import ProcessRss
from jarvis.config.agents_config import AgentsConfig
from jarvis.contracts import AgentRecord
from jarvis.mac.send_approval import SEND_TOOLS
from jarvis.sdk import ClaudeGateway
from jarvis.sdk.read_tools import READ_TOOLS
from jarvis.sdk.sdk_session import SdkSession
from jarvis.sdk.worker_policy import WorkerPolicy
from jarvis.skills.skills import Skills


class AgentOpener:
    """Opens the Claude Code session of an agent.

    The session runs as role `agent` on the model and effort of the record, in `cwd`, with the
    prompt of `AgentPrompt`, the Claude Code default tools, the owner's skills, and the `jarvis`
    server: the Mac tools of `mac_tools()` without the tools in `SEND_TOOLS`, and `escalate`. The
    folder-policy hook bounds the file tools to `cwd`, `write_roots` and the policy's deny list,
    and a `PreToolUse` hook denies the names in `SEND_TOOLS`. With `resume`, the session
    continues the persisted session of the record. The log line of each open names the
    resident size of the process the open added.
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
        cwd: Path,
        write_roots: list[Path],
    ):
        self._config = config
        self._gateway = gateway
        self._prompt = prompt
        self._skills = skills
        self._policy = policy
        self._mac_tools = mac_tools
        self._ask = ask
        self._cwd = cwd
        self._write_roots = write_roots
        self._rss = ProcessRss()

    @property
    def cwd(self) -> Path:
        """The working folder of every agent session."""
        return self._cwd

    async def open(self, record: AgentRecord, resume: bool) -> SdkSession:
        """Connects and returns the session of `record`."""
        before = await self._rss.children()
        tools = [
            *(tool for tool in self._mac_tools() if tool.name not in SEND_TOOLS),
            EscalateTool(record.agent_id, self._ask).definition,
        ]
        session = await self._gateway.open(
            "agent",
            record.effort,
            f"agent-{record.short_id}",
            model=record.model,
            system_prompt=self._prompt.file(record),
            cwd=self._cwd,
            mcp=create_sdk_mcp_server("jarvis", tools=tools),
            mcp_tools=[tool.name for tool in tools],
            tools=READ_TOOLS,
            read_roots=[self._cwd],
            write_roots=self._write_roots,
            writes=bool(self._write_roots),
            tool_search=self._config.tool_search,
            deny=self._policy.deny(),
            settings=self._policy.write(f"agent-{record.short_id}"),
            plugins=self._skills.plugins(),
            fenced_tools=sorted(SEND_TOOLS),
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
