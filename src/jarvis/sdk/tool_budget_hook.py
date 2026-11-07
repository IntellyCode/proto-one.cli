import json
from collections import Counter
from typing import Any

from loguru import logger


class ToolBudgetHook:
    """`PreToolUse` hook on every tool that caps the calls of one client.

    The first `cap` calls pass through with no decision. A later call, and the `repeat_limit`-th
    call with an identical tool name and input, are denied.
    """

    def __init__(self, cap: int, repeat_limit: int = 3):
        self._cap = cap
        self._repeat_limit = repeat_limit
        self._calls = 0
        self._seen: Counter[tuple[str, str]] = Counter()

    async def __call__(self, input_data: dict, tool_use_id: str | None, context: Any) -> dict:
        """Counts the call and returns a deny decision once a limit is reached, `{}` otherwise."""
        key = (input_data["tool_name"], json.dumps(input_data["tool_input"], sort_keys=True))
        self._calls += 1
        self._seen[key] += 1
        if self._calls > self._cap:
            reason = f"Tool budget of {self._cap} calls is spent"
        elif self._seen[key] >= self._repeat_limit:
            reason = f"Identical {key[0]} call repeated {self._seen[key]} times"
        else:
            return {}
        logger.info("Denied {}: {}", key[0], reason)
        return {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "deny",
                "permissionDecisionReason": reason,
            }
        }
