"""The MCP text replies of the Mac tools.

`guarded` answers their errors as text.
"""

from collections.abc import Awaitable, Callable
from typing import Any

from jarvis.mac.access_error import AccessError
from jarvis.mac.osa_error import OsaError


def text(text: str) -> dict[str, Any]:
    """Returns the MCP content list that carries `text`."""
    return {"content": [{"type": "text", "text": text}]}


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
