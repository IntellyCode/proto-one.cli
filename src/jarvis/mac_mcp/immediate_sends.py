from collections.abc import Awaitable, Callable
from contextvars import ContextVar
from dataclasses import replace
from typing import Any

from claude_agent_sdk import SdkMcpTool, ToolAnnotations

from jarvis.sdk.tool_reply import text

SEND_TOOLS = frozenset(
    {"mail_send", "whatsapp_send", "whatsapp_send_file", "safari_submit", "safari_click"}
)
SEND = ToolAnnotations(destructiveHint=True, openWorldHint=True)


class ImmediateSends:
    """Runs the sends of the Mac tools at once, for clients that ask the owner themselves.

    `stage(readback, run)` is the `stage` callback of `Mac`: it records the send of the tool call
    in progress and returns an id. `wrap(definition)` returns `definition` unchanged for a tool
    outside `SEND_TOOLS`; for a send tool it returns a copy marked with `destructiveHint` and
    `openWorldHint` whose handler runs a staged send in the same call and answers with its
    outcome. A client lists `SEND_TOOLS` under its `ask` permission rules, so its own prompt,
    which shows the tool input, is the owner's yes. `safari_click` stages only for a click that
    submits a form.
    """

    def __init__(self) -> None:
        self._staged: ContextVar[list[Callable[[], Awaitable[str]]]] = ContextVar("staged")

    def stage(self, readback: str, run: Callable[[], Awaitable[str]]) -> str:
        """Records `run` for the tool call in progress and returns an action id."""
        self._staged.get().append(run)
        return "send"

    def wrap(self, definition: SdkMcpTool[Any]) -> SdkMcpTool[Any]:
        """Returns `definition`, marked and sending at once when it is a send tool."""
        if definition.name not in SEND_TOOLS:
            return definition

        async def handler(args: dict[str, Any]) -> dict[str, Any]:
            runs: list[Callable[[], Awaitable[str]]] = []
            token = self._staged.set(runs)
            try:
                reply = await definition.handler(args)
            finally:
                self._staged.reset(token)
            return text(await runs[0]()) if runs else reply

        return replace(definition, handler=handler, annotations=SEND)
