"""The screen tools of System 1."""

import time
from typing import Any

from claude_agent_sdk import SdkMcpTool, tool
from loguru import logger

from jarvis.mac.screen_shot import ScreenShot
from jarvis.mac.text_typer import TextTyper
from jarvis.mac.tool_reply import guarded
from jarvis.mac.window_finder import WindowFinder
from jarvis.mac.window_info import WindowInfo
from jarvis.sdk.tool_reply import READ_ONLY, text

AUTOMATION = (
    "System Events names the front app once the owner allows it for the terminal app that runs "
    "the assistant in System Settings, Privacy & Security, Automation."
)
LOOK_AT_SCREEN = (
    "look_at_screen",
    "Shows {owner}'s screen as it is now.\n"
    "\n"
    "- `scope` window, the default, shows his front window; `scope` screen shows the whole "
    "display that window is on.\n"
    "- The reply carries the front app's name and the window's title.",
    {
        "type": "object",
        "properties": {
            "reason": {
                "type": "string",
                "description": "What you look for, in a few words.",
            },
            "scope": {
                "type": "string",
                "enum": ["window", "screen"],
                "description": "window for his front window, the default; screen for the whole "
                "display that window is on.",
            },
        },
        "required": ["reason"],
    },
    READ_ONLY,
)

PASTE_HERE = (
    "type_text",
    "Pastes text at the caret of the field {owner} is typing in, in the app in front, with "
    "Command-V.\n"
    "\n"
    "- Text he selected in that field is replaced; his clipboard keeps the text.\n"
    "- The reply names the app the text went into, or why it stayed out.",
    {
        "type": "object",
        "properties": {
            "text": {
                "type": "string",
                "minLength": 1,
                "description": "The text exactly as it belongs in the field, with each line "
                "break as a newline.",
            },
        },
        "required": ["text"],
    },
)

COPY_TEXT = (
    "copy_text",
    "Puts text on {owner}'s clipboard, replacing what it held.",
    {
        "type": "object",
        "properties": {
            "text": {
                "type": "string",
                "minLength": 1,
                "description": "The text to put on the clipboard, exactly as he will paste it.",
            }
        },
        "required": ["text"],
    },
)


class ScreenTools:
    """The screen tools of System 1.

    `look_at_screen` shows his front window or its display with the app's name and the window's
    title. `type_text` pastes at his caret through `TextTyper.put_front` into the app in front,
    and `copy_text` fills his clipboard through `TextTyper.copy`. `tools()` builds fresh tool
    objects on each call.
    `JUDGED` names the tools the permission classifier judges under `claude.permissions: auto`.
    """

    SUMMARY = (
        "The screen: look at a window or the whole screen, type into the field in front, "
        "fill the clipboard."
    )
    JUDGED: frozenset[str] = frozenset()

    def __init__(
        self,
        windows: WindowFinder,
        shot: ScreenShot,
        typer: TextTyper,
        owner_label: str,
    ):
        self._windows = windows
        self._shot = shot
        self._typer = typer
        self._owner_label = owner_label

    def tools(self) -> list[SdkMcpTool[Any]]:
        """Returns a fresh list of the screen tools."""
        owner = self._owner_label
        return [
            tool(
                LOOK_AT_SCREEN[0],
                LOOK_AT_SCREEN[1].format(owner=owner),
                *LOOK_AT_SCREEN[2:],
            )(guarded(self._look)),
            tool(PASTE_HERE[0], PASTE_HERE[1].format(owner=owner), *PASTE_HERE[2:])(
                guarded(self._paste_here)
            ),
            tool(COPY_TEXT[0], COPY_TEXT[1].format(owner=owner), *COPY_TEXT[2:])(
                guarded(self._put)
            ),
        ]

    async def _look(self, args: dict[str, Any]) -> dict[str, Any]:
        started_ts = time.monotonic()
        window = await self._windows.front()
        scope = args.get("scope", "window")
        jpeg, width, height = await self._shot.take(window, scope)
        logger.debug("Screen look: scope={} took_s={:.2f}", scope, time.monotonic() - started_ts)
        return {
            "content": [
                {"type": "text", "text": self._caption(window, scope, width, height)},
                {"type": "image", "data": jpeg, "mimeType": "image/jpeg"},
            ]
        }

    async def _paste_here(self, args: dict[str, Any]) -> dict[str, Any]:
        return text(await self._typer.put_front(args["text"]))

    async def _put(self, args: dict[str, Any]) -> dict[str, Any]:
        await self._typer.copy(args["text"])
        return text(f"On the clipboard: {len(args['text'])} characters.")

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
