"""The `show_app` tool: the window Jarvis worked in for an app comes to the front."""

from typing import Literal

from pydantic import create_model

from jarvis.mac.app_front import AppFront
from jarvis.tools import Act, Args, Tool

LINE = "Any app: bring its window to the front."
"""The tool's line in System 1's prompt."""


class AppFrontTools:
    """The `show_app` tool.

    `tools()` returns a fresh list holding it. The tool brings forward the window Jarvis worked
    in for one app it drives, so the owner sees it; the app's content stays as it is.
    """

    def __init__(self, front: AppFront):
        self._front = front

    def tools(self) -> list[Tool]:
        """Returns a fresh list holding the `show_app` tool."""
        names = self._front.names()
        arguments = create_model(
            "Show", __base__=Args, __doc__="An app.", app=(Literal[tuple(names)], ...)
        )
        return [
            Tool(
                "show_app",
                "Brings forward the window Jarvis worked in for an app.\n"
                "\n"
                "- Safari raises Jarvis's own Safari window; Terminal raises the window Jarvis "
                "last ran a command in; every other app comes to the front with its front "
                "window.\n"
                "- A closed app launches.\n"
                "- The owner sees the window on screen.\n"
                f"- Apps: {', '.join(names)}.",
                arguments,
                Act.LOOK,
                self._show,
                reads=True,
            )
        ]

    async def _show(self, args: Args) -> str:
        name = await self._front.show(args.app)
        return f"{name} is in front."
