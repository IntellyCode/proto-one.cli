from typing import Any

from claude_agent_sdk import SdkMcpTool, tool

from jarvis.app.reload_trigger import ReloadTrigger

RELOAD_SCHEMA = {"type": "object", "properties": {}}


class SelfTools:
    """The tools System 1 uses on Jarvis itself.

    `reload` asks the `ReloadTrigger` for a restart, which reaches the Ctrl-R path: the trigger's
    `wait` hands the request to `ReloadWatch`, and `clear` readies the next one.
    """

    def __init__(self, trigger: ReloadTrigger) -> None:
        self._trigger = trigger

    @property
    def tools(self) -> list[SdkMcpTool[Any]]:
        """Returns a fresh list holding `reload`."""
        return [
            tool(
                "reload",
                "Restarts you with your newest code once the room is quiet, and you carry on "
                "with the conversation. Call it when the owner asks for it, for example after a "
                "task that changed your own files finishes.",
                RELOAD_SCHEMA,
            )(self._reload),
        ]

    async def _reload(self, args: dict[str, Any]) -> dict[str, Any]:
        self._trigger.request()
        return _text("Reloading once the room is quiet.")


def _text(text: str) -> dict[str, Any]:
    return {"content": [{"type": "text", "text": text}]}
