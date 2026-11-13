from collections.abc import Awaitable, Callable
from typing import Any

from claude_agent_sdk import SdkMcpTool, tool

from jarvis.app.reload_trigger import ReloadTrigger
from jarvis.app.shutdown_trigger import ShutdownTrigger

RELOAD_SCHEMA = {"type": "object", "properties": {}}
SHUT_DOWN_SCHEMA = {"type": "object", "properties": {}}


class SelfTools:
    """The tools System 1 uses on Jarvis itself.

    `reload` asks the `ReloadTrigger` for a restart, which reaches the Ctrl-R path: the trigger's
    `wait` hands the request to `ReloadWatch`, and `clear` readies the next one. `shut_down` asks
    the `ShutdownTrigger` to close Jarvis when the owner's own turn asks for it; the lifecycle
    closes once the turn is idle.
    """

    def __init__(
        self,
        trigger: ReloadTrigger,
        shutdown: ShutdownTrigger,
        owner: Callable[[], Awaitable[bool]],
    ) -> None:
        self._trigger = trigger
        self._shutdown = shutdown
        self._owner = owner

    @property
    def tools(self) -> list[SdkMcpTool[Any]]:
        """Returns a fresh list holding `reload` and `shut_down`."""
        return [
            tool(
                "reload",
                "Restarts you with your newest code once the room is quiet, and you carry on "
                "with the conversation. Call it when the owner asks for it, for example after a "
                "task that changed your own files finishes.",
                RELOAD_SCHEMA,
            )(self._reload),
            tool(
                "shut_down",
                "Closes Jarvis the way Ctrl+D does, once your current reply has been spoken. "
                "Call it when the owner asks you to shut down, close or quit, after a goodbye of "
                "a few words.",
                SHUT_DOWN_SCHEMA,
            )(self._shut_down),
        ]

    async def _reload(self, args: dict[str, Any]) -> dict[str, Any]:
        self._trigger.request()
        return _text("Reloading once the room is quiet.")

    async def _shut_down(self, args: dict[str, Any]) -> dict[str, Any]:
        if not await self._owner():
            return _text(
                "Closing Jarvis follows the owner's own request; this one came from another voice."
            )
        self._shutdown.request()
        return _text("Closing once this reply has been spoken.")


def _text(text: str) -> dict[str, Any]:
    return {"content": [{"type": "text", "text": text}]}
