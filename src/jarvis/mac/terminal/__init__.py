"""Terminal: tabs opened in folders, lines entered and scrollback read."""

from jarvis.mac.app import App
from jarvis.mac.context import MacContext
from jarvis.tools import Tool

NAME = "Terminal"
BUNDLE = "com.apple.Terminal"


def _tools(context: MacContext) -> list[Tool]:
    from jarvis.mac.terminal.terminal_app import TerminalApp
    from jarvis.mac.terminal.terminal_tools import TerminalTools

    terminal = TerminalApp(context.app(NAME, BUNDLE))
    context.own_windows[NAME] = terminal.raise_last
    return TerminalTools(terminal).tools()


TERMINAL = App(
    switch="terminal",
    line="Terminal: run a command, type into a window, read a window, list the windows.",
    look_line="Terminal: read a window, list the windows.",
    tools=_tools,
    automation=(NAME,),
)
