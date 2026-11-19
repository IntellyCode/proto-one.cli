from collections.abc import Awaitable, Callable
from pathlib import Path

from claude_agent_sdk import McpSdkServerConfig
from pydantic import BaseModel, ConfigDict

from jarvis.contracts.literals import Effort, WorkerModel


class WorkerOptions(BaseModel):
    """The options one worker session opens with, as `ClaudeGateway.open` takes them.

    `mcp_tools` names the tools `worker_mcp` serves. `chrome` carries the Claude in Chrome tools
    into the session, Chrome opening on the first browser call. `auto_compact` turns the CLI's
    compaction of the conversation near its window on. `tool_search` defers the tool schemas
    behind `ToolSearch`. `plugin` is the root of the owner's plugin the session loads.
    """

    model_config = ConfigDict(arbitrary_types_allowed=True)

    effort: Effort
    job_id: str
    system_prompt: Path
    cwd: Path
    tools: list[str]
    read_roots: list[Path]
    write_roots: list[Path]
    writes: bool
    trusted: bool
    settings: Path
    deny: list[str]
    max_budget_usd: float
    worker_mcp: McpSdkServerConfig
    mcp_tools: list[str]
    model: WorkerModel | None = None
    loop_guard: bool = True
    chrome: Callable[[], Awaitable[bool]] | None = None
    auto_compact: bool = True
    tool_search: bool = False
    plugin: Path | None = None
