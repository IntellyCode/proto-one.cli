"""The WhatsApp tools of a worker: finding, opening and scrolling chats, and staged sends."""

import asyncio
import os
from collections.abc import Awaitable, Callable
from typing import Any, TypeVar

from claude_agent_sdk import SdkMcpTool, tool

from jarvis.mac.focus_keeper import FocusKeeper
from jarvis.mac.tool_reply import STAGED, guarded
from jarvis.mac.whatsapp_app import BUNDLE, WhatsAppApp
from jarvis.sdk.tool_reply import READ_ONLY, text

T = TypeVar("T")
RECENT = 5

CHATS = (
    "whatsapp_chats",
    "Lists the chat names of the owner's WhatsApp, one per line: the visible chat list, or the "
    "chats that match `query` when one is given.",
    {
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "description": "Part of a chat name; leave out for the visible chat list.",
            }
        },
    },
    READ_ONLY,
)

OPEN = (
    "whatsapp_open",
    "Opens the WhatsApp chat with exactly this name and answers its header, a draft the "
    "composer holds and the last five messages. A name that matches several chats answers the "
    "candidates.",
    {
        "type": "object",
        "properties": {
            "chat": {"type": "string", "description": "The chat's exact name."},
        },
        "required": ["chat"],
    },
)

SCROLL = (
    "whatsapp_scroll",
    "Scrolls the WhatsApp chat list or the open chat by pages and answers the chat names or "
    "the messages now visible.",
    {
        "type": "object",
        "properties": {
            "area": {
                "type": "string",
                "enum": ["chats", "messages"],
                "description": "The chat list or the messages of the open chat.",
            },
            "direction": {"type": "string", "enum": ["up", "down"]},
            "pages": {"type": "integer", "minimum": 1, "maximum": 10, "default": 1},
        },
        "required": ["area", "direction"],
    },
)

SEND = (
    "whatsapp_send",
    "Sends a WhatsApp message, one line or several, to the chat with exactly this name. The "
    "send waits for the owner's yes; the tool answers with the staged action.",
    {
        "type": "object",
        "properties": {
            "chat": {"type": "string", "description": "The chat's exact name."},
            "message": {"type": "string", "description": "The message text; lines allowed."},
        },
        "required": ["chat", "message"],
    },
)

SEND_FILE = (
    "whatsapp_send_file",
    "Sends a file or a photo from a readable absolute path to the WhatsApp chat with exactly "
    "this name, through the plus button, with an optional caption. The send waits for the "
    "owner's yes; the tool answers with the staged action.",
    {
        "type": "object",
        "properties": {
            "chat": {"type": "string", "description": "The chat's exact name."},
            "path": {"type": "string", "description": "The absolute path of the file."},
            "kind": {
                "type": "string",
                "enum": ["file", "photo"],
                "default": "file",
                "description": "photo sends through Photos and videos, file through File.",
            },
            "caption": {"type": "string", "description": "A caption under the file."},
        },
        "required": ["chat", "path"],
    },
)

CALL = (
    "whatsapp_call",
    "Starts a WhatsApp voice or video call with the chat of exactly this name. The call waits "
    "for the owner's yes; the tool answers with the staged action, and answers at once when "
    "WhatsApp offers no such call in that chat.",
    {
        "type": "object",
        "properties": {
            "chat": {"type": "string", "description": "The chat's exact name."},
            "kind": {"type": "string", "enum": ["voice", "video"]},
        },
        "required": ["chat", "kind"],
    },
)


class WhatsAppTools:
    """The WhatsApp tools of a worker.

    `tools()` returns a fresh list of every WhatsApp tool. Each tool runs the driver on a
    thread, one at a time, and gives the front back to the app that held it. Chats are found,
    opened and scrolled at once; `whatsapp_send`, `whatsapp_send_file` and `whatsapp_call` stage
    their act through `stage` and run it once the owner says yes. `whatsapp_send_file` reads the
    file's real path through `readable`.
    """

    def __init__(
        self,
        app: WhatsAppApp,
        keeper: FocusKeeper,
        stage: Callable[..., str],
        owner_label: str,
        readable: Callable[[str], Awaitable[str | None]],
    ):
        self._app = app
        self._keeper = keeper
        self._stage = stage
        self._owner = owner_label
        self._readable = readable
        self._gate = asyncio.Lock()

    def tools(self) -> list[SdkMcpTool[Any]]:
        """Returns a fresh list of the WhatsApp tools."""
        return [
            tool(*CHATS)(guarded(self._chats)),
            tool(*OPEN)(guarded(self._open)),
            tool(*SCROLL)(guarded(self._scroll)),
            tool(*SEND)(guarded(self._send)),
            tool(*SEND_FILE)(guarded(self._send_file)),
            tool(*CALL)(guarded(self._call)),
        ]

    async def _run(self, work: Callable[..., T], *args: Any) -> T:
        async with self._gate:
            before = await self._keeper.front()
            try:
                return await asyncio.to_thread(work, *args)
            finally:
                await self._keeper.restore(before, BUNDLE)

    async def _chats(self, args: dict[str, Any]) -> dict[str, Any]:
        query = args.get("query")
        if query:
            names = await self._run(self._app.search, query)
        else:
            names = await self._run(self._app.chats)
        return text("\n".join(names) if names else "No chats.")

    async def _open(self, args: dict[str, Any]) -> dict[str, Any]:
        chat = args["chat"]

        def look() -> tuple[str, str, list[str]]:
            header = self._app.open(chat)
            return header, self._app.draft(), self._app.messages(RECENT)

        header, draft, recent = await self._run(look)
        lines = [f"Open chat: {header}"]
        if draft:
            lines.append(f"The composer holds the draft: «{draft}»")
        lines += ["Last messages:", *recent]
        return text("\n".join(lines))

    async def _scroll(self, args: dict[str, Any]) -> dict[str, Any]:
        scroll = self._app.scroll_chats if args["area"] == "chats" else self._app.scroll_messages
        seen = await self._run(scroll, args["direction"], args.get("pages", 1))
        return text("\n".join(seen) if seen else "Nothing is visible.")

    async def _send(self, args: dict[str, Any]) -> dict[str, Any]:
        chat, message = args["chat"], args["message"]
        await self._run(self._app.open, chat)

        async def run() -> str:
            sent = await self._run(self._app.send_message, chat, message)
            return f"Sent to {chat}: {sent}"

        return self._staged(f"Send WhatsApp message to {chat}: «{message}»", run)

    async def _send_file(self, args: dict[str, Any]) -> dict[str, Any]:
        chat, kind, caption = args["chat"], args.get("kind", "file"), args.get("caption", "")
        path = await self._real(args["path"])
        readback = f"Send WhatsApp {kind} {os.path.basename(path)} to {chat}"
        if caption:
            readback += f" with caption «{caption}»"

        async def run() -> str:
            sent = await self._run(self._app.send_file, chat, path, kind, caption)
            return f"Sent {os.path.basename(path)} to {chat}: {sent}"

        await self._run(self._app.open, chat)
        return self._staged(readback, run)

    async def _call(self, args: dict[str, Any]) -> dict[str, Any]:
        chat, kind = args["chat"], args["kind"]

        def look() -> bool:
            self._app.open(chat)
            return self._app.call_available(kind)

        if not await self._run(look):
            return text(f"WhatsApp offers no {kind} call in {chat}.")

        async def run() -> str:
            return await self._run(self._app.call, chat, kind)

        return self._staged(f"Start a WhatsApp {kind} call with {chat}", run)

    async def _real(self, path: str) -> str:
        if not path.startswith("/"):
            raise ValueError(f"Give {path} as an absolute path starting with /.")
        real = os.path.realpath(path)
        reason = await self._readable(real)
        if reason is not None:
            raise ValueError(f"WhatsApp sends files from the task's readable folders: {reason}.")
        if not os.path.isfile(real):
            raise ValueError(f"WhatsApp sends single files; {path} is a folder or missing.")
        return real

    def _staged(self, readback: str, run: Callable[[], Awaitable[str]]) -> dict[str, Any]:
        action_id = self._stage(readback, run)
        return text(STAGED.format(id=action_id, owner=self._owner, readback=readback))
