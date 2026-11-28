"""The `show_app` tool of System 1: the window Jarvis worked in for an app comes to the front."""

from typing import Any

from claude_agent_sdk import SdkMcpTool, tool

from jarvis.mac.app_front import AppFront
from jarvis.mac.tool_reply import guarded
from jarvis.sdk.tool_reply import READ_ONLY, text


class AppFrontTools:
    """The `show_app` tool.

    `tools()` returns a fresh list holding it. The tool brings forward the window Jarvis worked
    in for one app it drives, so the owner sees it; the app's content stays as it is.
    `JUDGED` names the tools the permission classifier judges under `claude.permissions: auto`.
    """

    SUMMARY = "Any app: bring its window to the front."
    JUDGED: frozenset[str] = frozenset()

    def __init__(self, front: AppFront):
        self._front = front

    def tools(self) -> list[SdkMcpTool[Any]]:
        """Returns a fresh list holding the `show_app` tool."""
        names = self._front.names()
        return [
            tool(
                "show_app",
                "Brings forward the window Jarvis worked in for an app.\n"
                "\n"
                "- Safari raises Jarvis's own Safari window; Terminal raises the window Jarvis "
                "last ran a command in; every other app comes to the front with its front "
                "window.\n"
                "- A closed app launches.\n"
                "- The owner sees the window on screen.\n"
                f"- Apps: {', '.join(names)}.",
                {
                    "type": "object",
                    "properties": {"app": {"type": "string", "enum": names}},
                    "required": ["app"],
                },
                READ_ONLY,
            )(guarded(self._show))
        ]

    async def _show(self, args: dict[str, Any]) -> dict[str, Any]:
        name = await self._front.show(args["app"])
        return text(f"{name} is in front.")
