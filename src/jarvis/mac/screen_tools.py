"""The screen tools of the tasks the owner starts."""

import time
from collections.abc import Awaitable, Callable
from typing import Any

from claude_agent_sdk import SdkMcpTool, tool
from loguru import logger

from jarvis.mac.access_error import AccessError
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
    "Shows {owner}'s screen as it is now: his front window, or with scope screen the whole "
    "display that window is on, with the front app's name and the window's title. Each message "
    "you receive carries his screen as it was when he finished speaking, and that view is "
    "usually all you need; look only when it is insufficient for your objective, such as after "
    "you pasted or changed something and need to confirm it, or when the screen has changed.",
    {
        "type": "object",
        "properties": {
            "reason": {
                "type": "string",
                "description": "Why the view you hold is insufficient, in a few words.",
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

VIEW_NOTE = (
    "This image is {owner}'s screen at the moment he finished speaking, captured for this "
    "message. It is your current view, and it is usually all you need. Look again only when this "
    "view is insufficient for your objective: after you have pasted or changed something and need "
    "to confirm it, when he says the screen changed, or when you strongly suspect it did. That is "
    "rarely the case; look sparingly."
)

TYPE_TEXT = (
    "type_text",
    "Pastes text at the caret of the field {owner} is typing in, in the front app, with "
    "Command-V; text he selected in that field is replaced, and his clipboard keeps the text. "
    "Pass app with the front app's name from the screen you hold, so the text lands only in that "
    "app. The reply says whether the text was pasted, or why it stayed out.",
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
                "description": "The front app's name from the screen you hold, for example Mail.",
            },
        },
        "required": ["text", "app"],
    },
)

PASTE_HERE = (
    "type_text",
    "Pastes text at the caret of the field {owner} is typing in, in the app in front, with "
    "Command-V: the tool for his words when he asks you to paste or transcribe what he says "
    "into the field. Text he selected in that field is replaced, and his clipboard keeps the "
    "text. The reply names the app the text went into, or why it stayed out.",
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
    title and logs each look with its reason and time, `type_text` pastes at his caret, and
    `copy_text` fills his clipboard through
    `TextTyper.copy`, in its turn at the typing gate. The look, the typing and the copy run while
    `absence` returns an empty string; any other answer is the clause that names the cause, and
    the refusal states it. `tools()` builds fresh tool objects on each call. `quick_tools()`
    builds System 1's `type_text`, which pastes into the app in front through
    `TextTyper.put_front`, and its `copy_text`, both gated by System 1's own owner check.
    `view()` returns the
    front window with a note for the screen task's next message.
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
        """Returns System 1's `type_text` and `copy_text`, which its own owner check gates."""
        owner = self._owner_label
        return [
            tool(PASTE_HERE[0], PASTE_HERE[1].format(owner=owner), *PASTE_HERE[2:])(
                guarded(self._paste_here)
            ),
            tool(COPY_TEXT[0], COPY_TEXT[1].format(owner=owner), *COPY_TEXT[2:])(
                guarded(self._put)
            ),
        ]

    async def view(self) -> list[dict[str, Any]]:
        """Returns the owner's front window as message content blocks: the note and the image.

        The list is empty while `absence` names a cause and when the capture fails.
        """
        if await self._absence():
            return []
        window = await self._windows.front()
        try:
            jpeg, width, height = await self._shot.take(window, "window")
        except (AccessError, RuntimeError) as error:
            logger.warning("Screen view failed: {}", error)
            return []
        caption = self._caption(window, "window", width, height)
        note = VIEW_NOTE.format(owner=self._owner_label)
        return [
            {"type": "text", "text": f"{note} {caption}"},
            {
                "type": "image",
                "source": {"type": "base64", "media_type": "image/jpeg", "data": jpeg},
            },
        ]

    async def _look(self, args: dict[str, Any]) -> dict[str, Any]:
        reason = await self._absence()
        if reason:
            return text(self._refusal(reason))
        started_ts = time.monotonic()
        window = await self._windows.front()
        scope = args.get("scope", "window")
        jpeg, width, height = await self._shot.take(window, scope)
        logger.info(
            "Screen look ({}) in {:.2f} s: {}",
            scope,
            time.monotonic() - started_ts,
            args.get("reason", ""),
        )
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

    async def _paste_here(self, args: dict[str, Any]) -> dict[str, Any]:
        return text(await self._typer.put_front(args["text"]))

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
