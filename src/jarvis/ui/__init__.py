from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from jarvis.ui.terminal_ui import TerminalUI

__all__ = ["TerminalUI"]


def __getattr__(name: str):
    if name == "TerminalUI":
        from jarvis.ui.terminal_ui import TerminalUI

        return TerminalUI
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
