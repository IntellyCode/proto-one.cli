from collections.abc import Awaitable, Callable
from typing import Any

from loguru import logger

OPEN_TOOLS = frozenset({"mcp__jarvis__speak", "ToolSearch"})
REASON = "The owner kept talking; this turn was replaced."


class CommitGateHook:
    """`PreToolUse` hook that holds each tool call until its reply's turn commits.

    `wait(tool_use_id)` decides the call: True passes it with `{}` and False denies it with the
    reason "The owner kept talking; this turn was replaced.". `mcp__jarvis__speak` and
    `ToolSearch` pass at once.
    """

    def __init__(self, wait: Callable[[str | None], Awaitable[bool]]):
        self._wait = wait

    async def __call__(self, input_data: dict, tool_use_id: str | None, context: Any) -> dict:
        """Returns `{}` for an open tool or a committed turn, else the deny decision."""
        tool = input_data["tool_name"]
        if tool in OPEN_TOOLS or await self._wait(tool_use_id):
            return {}
        logger.debug("Denied {}: {}", tool, REASON)
        return {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "deny",
                "permissionDecisionReason": REASON,
            }
        }
