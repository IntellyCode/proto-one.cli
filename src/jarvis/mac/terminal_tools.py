"""The Terminal tools of System 1: open a window in a folder, enter a line, list the windows."""

import os
from typing import Any

from claude_agent_sdk import SdkMcpTool, tool

from jarvis.mac.terminal_app import TerminalApp
from jarvis.mac.tool_reply import guarded
from jarvis.sdk.tool_reply import EMPTY_SCHEMA, READ_ONLY, text

RUN = (
    "terminal_run",
    "Opens a new Terminal window in a folder, runs a command there and returns the window's "
    "id.\n"
    "\n"
    "- A command is for example `claude` or `git status`.\n"
    "- The window stays open for the owner and Terminal comes to the front.",
    {
        "type": "object",
        "properties": {
            "folder": {"type": "string", "description": "The absolute path of the folder."},
            "command": {
                "type": "string",
                "description": "The command line to run; left out, the window only opens there.",
            },
        },
        "required": ["folder"],
    },
)

TYPE = (
    "terminal_type",
    "Enters a line of text in a Terminal window, followed by Return.\n"
    "\n"
    "- The line is a command for the shell or the answer for the program the window runs.\n"
    "- `window` is the id that `terminal_run` or `terminal_windows` returns.",
    {
        "type": "object",
        "properties": {
            "window": {"type": "integer", "description": "The window's id."},
            "text": {"type": "string", "description": "The line to enter."},
        },
        "required": ["window", "text"],
    },
)

WINDOWS = (
    "terminal_windows",
    "Lists the Terminal windows.\n"
    "\n"
    "- Each line holds the id, the title and whether the tab is busy running a command.",
    EMPTY_SCHEMA,
    READ_ONLY,
)


class TerminalTools:
    """The Terminal tools of System 1.

    `tools()` returns a fresh list of the Terminal tools. Every tool runs at once and runs any
    command its caller gives it, in any folder that exists.
    """

    SUMMARY = "Terminal: run a command, type into a window, list the windows."

    def __init__(self, app: TerminalApp):
        self._app = app

    def tools(self) -> list[SdkMcpTool[Any]]:
        """Returns a fresh list of the Terminal tools."""
        return [
            tool(*RUN)(guarded(self._run)),
            tool(*TYPE)(guarded(self._type)),
            tool(*WINDOWS)(guarded(self._windows)),
        ]

    async def _run(self, args: dict[str, Any]) -> dict[str, Any]:
        folder = os.path.expanduser(args["folder"])
        if not os.path.isabs(folder):
            raise ValueError(f"{args['folder']} is relative; Terminal takes absolute paths.")
        if not os.path.isdir(folder):
            raise ValueError(f"{folder} is no folder.")
        command = args.get("command", "")
        window = await self._app.open(folder, command)
        ran = f" and ran `{command}`" if command else ""
        return text(f"Terminal window {window} is open in {folder}{ran}.")

    async def _type(self, args: dict[str, Any]) -> dict[str, Any]:
        await self._app.enter(args["window"], args["text"])
        return text(f"Entered the line in Terminal window {args['window']}.")

    async def _windows(self, args: dict[str, Any]) -> dict[str, Any]:
        lines = await self._app.windows()
        return text("\n".join(lines) or "Terminal has no window open.")
