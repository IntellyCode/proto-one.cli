from typing import Any

from claude_agent_sdk import SdkMcpTool

from jarvis.tools import Tool, Toolset


def served(tools: list[Tool]) -> list[SdkMcpTool[Any]]:
    """Returns `tools` as the `jarvis` server serves them, with no time limit."""
    return Toolset(tools, None).wrapped
