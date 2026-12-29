"""Safari: tabs, pages, bookmarks and the page actions."""

from jarvis.mac.app import App
from jarvis.mac.context import MacContext
from jarvis.tools import Tool

NAME = "Safari"
BUNDLE = "com.apple.Safari"


def _tools(context: MacContext) -> list[Tool]:
    from jarvis.mac.safari.safari_app import SafariApp
    from jarvis.mac.safari.safari_bookmarks import BOOKMARKS, SafariBookmarks
    from jarvis.mac.safari.safari_page import SafariPage
    from jarvis.mac.safari.safari_tools import SafariTools

    safari = SafariApp(context.app(NAME, BUNDLE))
    context.own_windows[NAME] = safari.raise_own
    return SafariTools(
        safari,
        SafariPage(safari),
        SafariBookmarks(BOOKMARKS),
        context.approval,
        context.readable,
        context.writable,
        context.safe,
    ).tools()


SAFARI = App(
    switch="safari",
    line="Safari: your own window with tabs, page text, links, find, bookmarks, clicks, "
    "forms, uploads and scripts.",
    look_line="Safari: your own window with tabs, page text, links, find and bookmarks.",
    tools=_tools,
    automation=(NAME,),
)
