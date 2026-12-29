"""The screen: a look at it, typing into the field in front and the clipboard."""

from jarvis.mac.app import App
from jarvis.mac.context import MacContext
from jarvis.tools import Tool


def _tools(context: MacContext) -> list[Tool]:
    import Quartz

    from jarvis.mac.screen.screen_shot import ScreenShot
    from jarvis.mac.screen.screen_tools import ScreenTools
    from jarvis.mac.screen.window_finder import WindowFinder

    windows = WindowFinder(context.keeper, Quartz)
    shot = ScreenShot(context.runner, Quartz)
    return ScreenTools(windows, shot, context.typer, context.owner).tools()


SCREEN = App(
    switch="screen",
    line="The screen: look at a window or the whole screen, type into the field in front, "
    "fill the clipboard.",
    look_line="The screen: look at a window or the whole screen.",
    tools=_tools,
)
