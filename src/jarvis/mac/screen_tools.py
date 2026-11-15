"""The screen tools of the tasks the owner starts."""

from collections.abc import Awaitable, Callable
from typing import Any

from claude_agent_sdk import SdkMcpTool, ToolAnnotations, tool

from jarvis.mac.screen_shot import ScreenShot
from jarvis.mac.text_typer import TextTyper
from jarvis.mac.tool_reply import guarded, text
from jarvis.mac.window_finder import WindowFinder
from jarvis.mac.window_info import WindowInfo

READ_ONLY = ToolAnnotations(readOnlyHint=True)
AUTOMATION = (
    "System Events names the front app once the owner allows it for the terminal app that runs "
    "the assistant in System Settings, Privacy & Security, Automation."
)
LOOK_AT_SCREEN = (
    "look_at_screen",
    "Shows {owner}'s screen as he sees it now: his front window, or with scope screen the "
    "whole display that window is on, with the front app's name and the window's title. Look "
    "when his words refer to something on his screen, such as this email, this page or look at "
    "this, or when he asks you to look; look again for each new request about the screen, since "
    "the screen changes between messages.",
    {
        "type": "object",
        "properties": {
            "scope": {
                "type": "string",
                "enum": ["window", "screen"],
                "description": "window for his front window, the default; screen for the whole "
                "display that window is on.",
            }
        },
    },
    READ_ONLY,
)

TYPE_TEXT = (
    "type_text",
    "Writes text at the caret of the field {owner} is typing in, in the front app, as if he "
    "had typed it; text he selected in that field is replaced. Pass app with the front app's "
    "name from your latest look, so the text lands only in that app. The reply says where the "
    "text went: typed into the app, or on the clipboard with the reason, for him to paste with "
    "Command-V.",
    {
        "type": "object",
        "properties": {
            "text": {
                "type": "string",
                "minLength": 1,
                "description": "The text exactly as it belongs in the field, with each line "
                "break as a newline.",
            },
            "app": {
                "type": "string",
                "description": "The front app's name from your latest look, for example Mail.",
            },
        },
        "required": ["text", "app"],
    },
)

COPY_TEXT = (
    "copy_text",
    "Puts text on {owner}'s clipboard, replacing what it held, for him to paste where he "
    "likes. Use it when he asks you to copy something, with the text you already have.",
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
    """The screen tools of the tasks the owner starts.

    `look_at_screen` shows his front window or its display with the app's name and the window's
    title, `type_text` writes at his caret, and `copy_text` fills his clipboard through
    `TextTyper.copy`, in its turn at the typing gate. The look, the typing and the copy run while
    `absence` returns an empty string; any other answer is the clause that names the cause, and
    the refusal states it. `tools()` builds fresh tool objects on each call. `quick_tools()`
    builds System 1's `copy_text`, which System 1's own owner check gates.
    """

    def __init__(
        self,
        windows: WindowFinder,
        shot: ScreenShot,
        typer: TextTyper,
        absence: Callable[[], Awaitable[str]],
        owner_label: str,
    ):
        self._windows = windows
        self._shot = shot
        self._typer = typer
        self._absence = absence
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
            tool(TYPE_TEXT[0], TYPE_TEXT[1].format(owner=owner), *TYPE_TEXT[2:])(
                guarded(self._type)
            ),
            tool(COPY_TEXT[0], COPY_TEXT[1].format(owner=owner), *COPY_TEXT[2:])(
                guarded(self._copy)
            ),
        ]

    def quick_tools(self) -> list[SdkMcpTool[Any]]:
        """Returns a fresh list holding System 1's `copy_text`, which System 1's own check gates."""
        return [
            tool(COPY_TEXT[0], COPY_TEXT[1].format(owner=self._owner_label), *COPY_TEXT[2:])(
                guarded(self._put)
            )
        ]

    async def _look(self, args: dict[str, Any]) -> dict[str, Any]:
        reason = await self._absence()
        if reason:
            return text(self._refusal(reason))
        window = await self._windows.front()
        scope = args.get("scope", "window")
        jpeg, width, height = await self._shot.take(window, scope)
        return {
            "content": [
                {"type": "text", "text": self._caption(window, scope, width, height)},
                {"type": "image", "data": jpeg, "mimeType": "image/jpeg"},
            ]
        }

    async def _type(self, args: dict[str, Any]) -> dict[str, Any]:
        reason = await self._absence()
        if reason:
            return text(self._refusal(reason))
        return text(await self._typer.put(args["text"], args["app"]))

    async def _copy(self, args: dict[str, Any]) -> dict[str, Any]:
        reason = await self._absence()
        if reason:
            return text(self._refusal(reason))
        return await self._put(args)

    async def _put(self, args: dict[str, Any]) -> dict[str, Any]:
        await self._typer.copy(args["text"])
        return text(f"On the clipboard: {len(args['text'])} characters.")

    def _caption(
        self, window: WindowInfo | None, scope: str, width: int, height: int
    ) -> str:
        if window is None:
            return (
                f"The main display, {width} by {height} pixels; the front app is unknown. "
                f"{AUTOMATION}"
            )
        title = f" with the window «{window.title}»" if window.title else ""
        if scope == "window" and window.window_id is not None:
            return (
                f"{window.app} is in front{title}; this is its window, {width} by {height} "
                "pixels."
            )
        return (
            f"{window.app} is in front{title}; this is the whole display, {width} by {height} "
            "pixels."
        )

    def _refusal(self, reason: str) -> str:
        return (
            f"{self._owner_label}'s screen opens on his own words while he is present in the "
            f"conversation of this task, and {reason}; say so in your report."
        )
