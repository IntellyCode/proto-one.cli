import json
from collections import Counter
from typing import Any

from loguru import logger


class RepeatBreakerHook:
    """`PreToolUse` hook on every tool that breaks a loop of identical calls.

    The `repeat_limit`-th call with an identical tool name and input is denied with the reason
    "Identical <tool> call repeated <n> times"; every other call passes with no decision.
    """

    def __init__(self, repeat_limit: int = 3):
        self._repeat_limit = repeat_limit
        self._seen: Counter[tuple[str, str]] = Counter()

    async def __call__(self, input_data: dict, tool_use_id: str | None, context: Any) -> dict:
        """Returns a deny decision from the `repeat_limit`-th identical call on, `{}` before it."""
        key = (input_data["tool_name"], json.dumps(input_data["tool_input"], sort_keys=True))
        self._seen[key] += 1
        if self._seen[key] < self._repeat_limit:
            return {}
        reason = f"Identical {key[0]} call repeated {self._seen[key]} times"
        logger.info("Denied {}: {}", key[0], reason)
        return {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "deny",
                "permissionDecisionReason": reason,
            }
        }
