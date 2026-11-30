"""The Terminal tools of System 1: open a window in a folder, enter a line, list the windows."""

import os
from typing import Any

from claude_agent_sdk import SdkMcpTool, tool

from jarvis.mac.terminal_app import TerminalApp
from jarvis.mac.tool_reply import guarded
from jarvis.sdk.tool_reply import EMPTY_SCHEMA, READ_ONLY, text

RUN = (
    "terminal_run",
    "Opens a new Terminal tab in a folder in the background, runs a command there and returns "
    "its window's id.\n"
    "\n"
    "- A command is for example `claude` or `git status`.\n"
    "- The tab stays open for the owner; Terminal stays behind the app in front, and "
    "`show_app` brings it forward.",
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

READ = (
    "terminal_read",
    "Returns the text of a Terminal window: the end of its scrollback, the visible screen "
    "included.\n"
    "\n"
    "- `window` is the id that `terminal_run` or `terminal_windows` returns.\n"
    "- A long scrollback is clipped at the front and the reply says how many characters.",
    {
        "type": "object",
        "properties": {"window": {"type": "integer", "description": "The window's id."}},
        "required": ["window"],
    },
    READ_ONLY,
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
    command its caller gives it, in any folder that exists. `terminal_read` returns at most
    `read_chars` characters, the end of the window's scrollback.
    `JUDGED` names the tools the permission classifier judges under `claude.permissions: auto`.
    """

    SUMMARY = "Terminal: run a command, type into a window, read a window, list the windows."
    JUDGED: frozenset[str] = frozenset({"terminal_run", "terminal_type"})

    def __init__(self, app: TerminalApp, read_chars: int):
        self._app = app
        self._read_chars = read_chars

    def tools(self) -> list[SdkMcpTool[Any]]:
        """Returns a fresh list of the Terminal tools."""
        return [
            tool(*RUN)(guarded(self._run)),
            tool(*TYPE)(guarded(self._type)),
            tool(*READ)(guarded(self._read)),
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

    async def _read(self, args: dict[str, Any]) -> dict[str, Any]:
        screen = (await self._app.text(args["window"])).rstrip()
        if len(screen) <= self._read_chars:
            return text(screen or f"Terminal window {args['window']} holds no text.")
        cut = len(screen) - self._read_chars
        return text(f"[{cut} earlier characters clipped]\n{screen[cut:]}")

    async def _windows(self, args: dict[str, Any]) -> dict[str, Any]:
        lines = await self._app.windows()
        return text("\n".join(lines) or "Terminal has no window open.")
