from collections.abc import Awaitable, Callable
from typing import Any

from loguru import logger

REASON = "Chrome is still opening; try the browser again in a moment."


class ChromeHook:
    """`PreToolUse` hook on the Claude in Chrome tools that holds each call until Chrome answers.

    `ready()` decides the call: True passes it with `{}` and False denies it with the reason
    "Chrome is still opening; try the browser again in a moment.". With a `gate` (the commit gate
    hook), the call waits for the gate first and a gate decision other than `{}` is the hook's
    answer: `ready()` runs only for a call the gate passes.
    """

    def __init__(
        self,
        ready: Callable[[], Awaitable[bool]],
        gate: Callable[[dict, str | None, Any], Awaitable[dict]] | None = None,
    ):
        self._ready = ready
        self._gate = gate

    async def __call__(self, input_data: dict, tool_use_id: str | None, context: Any) -> dict:
        """Returns the gate's decision when it holds one, `{}` when `ready()` is True, else deny."""
        if self._gate is not None:
            decision = await self._gate(input_data, tool_use_id, context)
            if decision:
                return decision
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
