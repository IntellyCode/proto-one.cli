"""The screen tools: look, type into the field in front, fill the clipboard."""

import time
from typing import Any

from loguru import logger

from jarvis.mac.caret_typer import CaretTyper
from jarvis.mac.screen.screen_args import Copy, Look, Paste
from jarvis.mac.screen.screen_shot import ScreenShot
from jarvis.mac.screen.window_finder import WindowFinder
from jarvis.mac.screen.window_info import WindowInfo
from jarvis.tools import Act, Tool

AUTOMATION = (
    "System Events names the front app once the owner allows it for the terminal app that runs "
    "the assistant in System Settings, Privacy & Security, Automation."
)


class ScreenTools:
    """The screen tools.

    `look_at_screen` shows his front window or its display with the app's name and the window's
    title. `type_text` pastes at his caret through `CaretTyper.put_front` into the app in front,
    and `copy_text` fills his clipboard through `CaretTyper.copy`. `tools()` builds fresh tool
    objects on each call.
    """

    def __init__(
        self,
        windows: WindowFinder,
        shot: ScreenShot,
        typer: CaretTyper,
        owner_label: str,
    ):
        self._windows = windows
        self._shot = shot
        self._typer = typer
        self._owner_label = owner_label

    def tools(self) -> list[Tool]:
        """Returns a fresh list of the screen tools."""
        owner = self._owner_label
        return [
            Tool(
                "look_at_screen",
                f"Shows {owner}'s screen as it is now.\n"
                "\n"
                "- `scope` window, the default, shows his front window; `scope` screen shows the "
                "whole display that window is on.\n"
                "- The reply carries the front app's name and the window's title.",
                Look,
                Act.LOOK,
                self._look,
                reads=True,
            ),
            Tool(
                "type_text",
                f"Pastes text at the caret of the field {owner} is typing in, in the app in "
                "front, with Command-V.\n"
                "\n"
                "- Text he selected in that field is replaced; his clipboard keeps the text.\n"
                "- The reply names the app the text went into, or why it stayed out.",
                Paste,
                Act.CHANGE,
                self._paste_here,
            ),
            Tool(
                "copy_text",
                f"Puts text on {owner}'s clipboard, replacing what it held.",
                Copy,
                Act.CHANGE,
                self._put,
            ),
        ]

    async def _look(self, args: Look) -> dict[str, Any]:
        started_ts = time.monotonic()
        window = await self._windows.front()
        jpeg, width, height = await self._shot.take(window, args.scope)
        logger.debug(
            "Screen look: scope={} took_s={:.2f}", args.scope, time.monotonic() - started_ts
        )
        return {
            "content": [
                {"type": "text", "text": self._caption(window, args.scope, width, height)},
                {"type": "image", "data": jpeg, "mimeType": "image/jpeg"},
            ]
        }

    async def _paste_here(self, args: Paste) -> str:
        return await self._typer.put_front(args.text)

    async def _put(self, args: Copy) -> str:
        await self._typer.copy(args.text)
        return f"On the clipboard: {len(args.text)} characters."

    def _caption(self, window: WindowInfo | None, scope: str, width: int, height: int) -> str:
        if window is None:
            return (
                f"The main display, {width} by {height} pixels; the front app is unknown. "
                f"{AUTOMATION}"
            )
        title = f" with the window «{window.title}»" if window.title else ""
        if scope == "window" and window.window_id is not None:
            return (
                f"{window.app} is in front{title}; this is its window, {width} by {height} pixels."
            )
        return (
            f"{window.app} is in front{title}; this is the whole display, {width} by {height} "
            "pixels."
        )
