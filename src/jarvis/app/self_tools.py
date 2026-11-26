from collections.abc import Callable
from typing import Any

from claude_agent_sdk import SdkMcpTool, tool

from jarvis.app.reload_trigger import ReloadTrigger
from jarvis.app.shutdown_trigger import ShutdownTrigger
from jarvis.sdk.tool_reply import EMPTY_SCHEMA, text


class SelfTools:
    """The tools System 1 uses on Jarvis itself.

    `reload` asks the `ReloadTrigger` for a restart, which reaches the Ctrl-R path: the trigger's
    `wait` hands the request to `ReloadWatch`, and `clear` readies the next one. The request
    carries the turn System 1 is answering, from `turn`. `shut_down` asks
    the `ShutdownTrigger` to close Jarvis; the lifecycle closes once the turn is idle. `chime`
    plays the configured on sound through `chime`.
    """

    def __init__(
        self,
        trigger: ReloadTrigger,
        shutdown: ShutdownTrigger,
        turn: Callable[[], str | None],
        chime: Callable[[], None],
    ) -> None:
        self._chime = chime
        self._trigger = trigger
        self._shutdown = shutdown
        self._turn = turn

    @property
    def tools(self) -> list[SdkMcpTool[Any]]:
        """Returns a fresh list holding `reload`, `shut_down` and `chime`."""
        return [
            tool(
                "reload",
                "Restarts you with your newest code once the room is quiet, and you carry on "
                "with the conversation. Call it when the owner asks for it, for example after a "
                "task that changed your own files finishes.",
                EMPTY_SCHEMA,
            )(self._reload),
            tool(
                "shut_down",
                "Closes you the way Ctrl+D does, once your current reply has been spoken. "
                "Call it when the owner asks you to shut down, close or quit, after a goodbye of "
                "a few words.",
                EMPTY_SCHEMA,
            )(self._shut_down),
            tool(
                "chime",
                "Plays the short on sound. Call it, with no text, when a background task you "
                "started for him finishes and he asked only to be pinged.",
                EMPTY_SCHEMA,
            )(self._ring),
        ]

    async def _reload(self, args: dict[str, Any]) -> dict[str, Any]:
        self._trigger.request(self._turn())
        return text("Reloading once the room is quiet.")

    async def _shut_down(self, args: dict[str, Any]) -> dict[str, Any]:
        self._shutdown.request()
        return text("Closing once this reply has been spoken.")

    async def _ring(self, args: dict[str, Any]) -> dict[str, Any]:
        self._chime()
        return text("The chime plays.")
