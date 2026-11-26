from typing import Any

from loguru import logger


class ToolFence:
    """`PreToolUse` hook that denies every call of a tool whose name is in `names`.

    A call's name is the part of `tool_name` after its last `__`, so the fence holds for the tools
    of every MCP server.
    """

    def __init__(self, names: frozenset[str]):
        self._names = names

    async def __call__(self, input_data: dict, tool_use_id: str | None, context: Any) -> dict:
        """Returns `{}` for a tool outside `names` and the deny decision for one inside."""
        tool = input_data["tool_name"]
        if tool.rsplit("__", 1)[-1] not in self._names:
            return {}
        reason = f"{tool} is closed to this session."
        logger.warning("Denied {}: {}", tool, reason)
        return {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "deny",
                "permissionDecisionReason": reason,
            }
        }
