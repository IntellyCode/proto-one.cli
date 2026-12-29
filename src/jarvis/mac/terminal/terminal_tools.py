"""The Terminal tools: open a tab in a folder, enter a line, read and list the windows."""

import os

from pydantic import Field

from jarvis.mac.terminal.terminal_app import TerminalApp
from jarvis.tools import Act, Args, Tool
from jarvis.tools.reply import EMPTY_SCHEMA

READ_CHARS = 20000
"""The most characters of scrollback, from the window's end, one `terminal_read` returns."""


class Run(Args):
    """A folder to open and a command for it."""

    folder: str = Field(description="The absolute path of the folder.")
    command: str = Field(
        "", description="The command line to run; left out, the window only opens there."
    )


class Window(Args):
    """A Terminal window named."""

    window: int = Field(description="The window's id.")


class Type(Window):
    """A line for a window."""

    text: str = Field(description="The line to enter.")


class TerminalTools:
    """The Terminal tools.

    Every command runs as given, in any folder that exists.
    """

    def __init__(self, app: TerminalApp, read_chars: int = READ_CHARS):
        self._app = app
        self._read_chars = read_chars

    def tools(self) -> list[Tool]:
        """Returns a fresh list of the Terminal tools."""
        return [
            Tool(
                "terminal_run",
                "Opens a new Terminal tab in a folder in the background, runs a command there and "
                "returns its window's id.\n"
                "\n"
                "- A command is for example `claude` or `git status`.\n"
                "- The tab stays open for the owner; Terminal stays behind the app in front, and "
                "`show_app` brings it forward.",
                Run,
                Act.JUDGED,
                self._run,
            ),
            Tool(
                "terminal_type",
                "Enters a line of text in a Terminal window, followed by Return.\n"
                "\n"
                "- The line is a command for the shell or the answer for the program the window "
                "runs.\n"
                "- `window` is the id that `terminal_run` or `terminal_windows` returns.",
                Type,
                Act.JUDGED,
                self._type,
            ),
            Tool(
                "terminal_read",
                "Returns the text of a Terminal window: the end of its scrollback, the visible "
                "screen included.\n"
                "\n"
                "- `window` is the id that `terminal_run` or `terminal_windows` returns.\n"
                "- A long scrollback is clipped at the front and the reply says how many "
                "characters.",
                Window,
                Act.LOOK,
                self._read,
                reads=True,
            ),
            Tool(
                "terminal_windows",
                "Lists the Terminal windows.\n"
                "\n"
                "- Each line holds the id, the title and whether the tab is busy running a "
                "command.",
                EMPTY_SCHEMA,
                Act.LOOK,
                self._windows,
                reads=True,
            ),
        ]

    async def _run(self, args: Run) -> str:
        folder = os.path.expanduser(args.folder)
        if not os.path.isabs(folder):
            raise ValueError(f"{args.folder} is relative; Terminal takes absolute paths.")
        if not os.path.isdir(folder):
            raise ValueError(f"{folder} is no folder.")
        window = await self._app.open(folder, args.command)
        ran = f" and ran `{args.command}`" if args.command else ""
        return f"Terminal window {window} is open in {folder}{ran}."

    async def _type(self, args: Type) -> str:
        await self._app.enter(args.window, args.text)
        return f"Entered the line in Terminal window {args.window}."

    async def _read(self, args: Window) -> str:
        screen = (await self._app.text(args.window)).rstrip()
        if len(screen) <= self._read_chars:
            return screen or f"Terminal window {args.window} holds no text."
        cut = len(screen) - self._read_chars
        return f"[{cut} earlier characters clipped]\n{screen[cut:]}"

    async def _windows(self, args: dict) -> str:
        return "\n".join(await self._app.windows()) or "Terminal has no window open."
