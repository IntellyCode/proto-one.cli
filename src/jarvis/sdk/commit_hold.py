import asyncio
import time
from typing import Any, Literal

from loguru import logger

HoldState = Literal["open", "armed", "refusing"]
PASSING = "ToolSearch"
REFUSAL = "The owner kept speaking; his next words come in the next message."
DENIED = {
    "hookSpecificOutput": {
        "hookEventName": "PreToolUse",
        "permissionDecision": "deny",
        "permissionDecisionReason": REFUSAL,
    }
}


class CommitHold:
    """The `PreToolUse` hook that holds System 1's tool calls until the owner's turn commits.

    The hold is `open` at the start: every call goes on to the session's permission rules at once.
    `arm()` makes each call of the session's main thread wait; `release()` opens the hold and
    passes every waiting call on to the permission rules; `cancel()` denies every waiting call with
    `REFUSAL` and refuses the calls that follow until the next `arm()` or `release()`. The calls of
    a subagent (an input with `agent_id`) and of `PASSING`, which loads tool schemas, pass at
    once. Each held call logs its tool and its wait.
    """

    def __init__(self):
        self._state: HoldState = "open"
        self._runs: asyncio.Future[bool] | None = None

    @property
    def state(self) -> HoldState:
        """Returns the state of the hold."""
        return self._state

    def arm(self):
        """Holds the calls that start from now until `release()` or `cancel()`."""
        self._decide(True)
        self._state = "armed"
        self._runs = asyncio.get_running_loop().create_future()

    def release(self):
        """Lets every held call run and opens the hold."""
        self._state = "open"
        self._decide(True)

    def cancel(self):
        """Denies every held call and refuses the calls that follow until the next arm."""
        self._state = "refusing"
        self._decide(False)

    async def __call__(
        self, input_data: Any, tool_use_id: str | None, context: Any
    ) -> dict[str, Any]:
        """Returns `{}` for a call that passes and the deny decision for a refused call."""
        name = input_data.get("tool_name", "")
        if input_data.get("agent_id") is not None or name == PASSING or self._state == "open":
            return {}
        runs = self._runs
        assert runs is not None
        started = time.monotonic()
        allowed = await asyncio.shield(runs)
        waited = time.monotonic() - started
        if not allowed:
            logger.info("Held tool call {} refused after {:.2f} s", name, waited)
            return DENIED
        logger.info("Held tool call {} released after {:.2f} s", name, waited)
        return {}

    def _decide(self, runs: bool):
        if self._runs is not None and not self._runs.done():
            self._runs.set_result(runs)
        if not runs:
            self._runs = _decided(False)


def _decided(runs: bool) -> asyncio.Future[bool]:
    future: asyncio.Future[bool] = asyncio.get_running_loop().create_future()
    future.set_result(runs)
    return future
