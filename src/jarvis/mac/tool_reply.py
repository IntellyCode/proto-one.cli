"""The replies and parameter schemas the Mac tool sets share.

`guarded` answers their errors as text, `STAGED` is the reply to a staged action, and `N` and
`LIMIT` are the count parameters of their listing tools.
"""

from collections.abc import Awaitable, Callable
from typing import Any

from jarvis.mac.access_error import AccessError
from jarvis.mac.osa_error import OsaError
from jarvis.sdk.tool_reply import text

ALREADY = "You already said so; the reply ends here unless more was asked."
STAGED = (
    "Staged as {id}. The gate reads this back to {owner} in its turn, one staged action at a "
    "time: «{readback}». Finish the parts of the task that stand without his answer, then end "
    "your turn and name the open action in `detail`. A message follows with `{id} done: ...`, "
    "`{id} failed: ...`, `{id} dropped: ...` or `{id} expired: ...`."
)
N = {
    "type": "integer",
    "minimum": 1,
    "maximum": 200,
    "default": 20,
    "description": "How many to list, at most 200; 20 by default.",
}
LIMIT = {
    "type": "integer",
    "minimum": 1,
    "maximum": 200,
    "default": 50,
    "description": "How many to list, at most 200; 50 by default.",
}


def guarded(
    handler: Callable[[dict[str, Any]], Awaitable[dict[str, Any]]],
) -> Callable[[dict[str, Any]], Awaitable[dict[str, Any]]]:
    """Returns `handler` with access, parsing, process and save errors answered as its text."""

    async def run(args: dict[str, Any]) -> dict[str, Any]:
        try:
            return await handler(args)
        except (AccessError, ValueError, OsaError, TimeoutError, RuntimeError) as error:
            return text(str(error))

    return run
