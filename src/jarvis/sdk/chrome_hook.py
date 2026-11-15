from collections.abc import Awaitable, Callable
from typing import Any

from loguru import logger

REASON = "Chrome is still opening; try the browser again in a moment."


class ChromeHook:
    """`PreToolUse` hook on the Claude in Chrome tools that holds each call until Chrome answers.

    `ready()` decides the call: True passes it with `{}` and False denies it with the reason
    "Chrome is still opening; try the browser again in a moment.".
    """

    def __init__(self, ready: Callable[[], Awaitable[bool]]):
        self._ready = ready

    async def __call__(self, input_data: dict, tool_use_id: str | None, context: Any) -> dict:
        """Returns `{}` when `ready()` is True and the deny decision when it is False."""
        if await self._ready():
            return {}
        logger.warning("Denied {}: {}", input_data["tool_name"], REASON)
        return {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "deny",
                "permissionDecisionReason": REASON,
            }
        }
