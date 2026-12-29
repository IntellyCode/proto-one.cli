"""The WhatsApp tools: finding, opening and scrolling chats, calls and sends."""

import asyncio
import os
from collections.abc import Callable
from typing import Any, TypeVar

from loguru import logger

from jarvis.mac.checked_path import given_path
from jarvis.mac.focus_keeper import FocusKeeper
from jarvis.mac.whatsapp import BUNDLE
from jarvis.mac.whatsapp.whatsapp_app import WhatsAppApp
from jarvis.mac.whatsapp.whatsapp_args import Call, Chat, Chats, Scroll, Send, SendFile
from jarvis.tools import Act, SendApproval, Tool

T = TypeVar("T")
RECENT = 5
BUSY = "Another WhatsApp act still holds the window; this call did nothing."
STOPPED = "The WhatsApp act was stopped before its end. Nothing was sent or called."
UNSURE = "The WhatsApp act was stopped at its last step: {left}. Read the chat before trying again."


class WhatsAppTools:
    """The WhatsApp tools.

    Each tool runs the driver on a thread and gives the front back to the app that held it. One
    act holds the window, from its start until its thread ends; a call that is cancelled stops
    its act before the next step and answers what may have left (`STOPPED`, `UNSURE`), and one
    cancelled while it waits for the window answers `BUSY`. Chats are found, opened and scrolled
    and calls start at once; `whatsapp_send` and `whatsapp_send_file` stage their send through
    `approval`: a call without `confirm` answers the preview and a code, a call with the code
    sends. `whatsapp_send_file` reads the file's real path through `readable`.
    """

    def __init__(
        self,
        app: WhatsAppApp,
        keeper: FocusKeeper,
        approval: SendApproval,
        readable: Callable[[str], str | None],
    ):
        self._app = app
        self._keeper = keeper
        self._approval = approval
        self._readable = readable
        self._gate = asyncio.Lock()
        self._working: asyncio.Task | None = None

    def tools(self) -> list[Tool]:
        """Returns a fresh list of the WhatsApp tools."""
        return [
            Tool(
                "whatsapp_chats",
                "Lists the chat names of the owner's WhatsApp, one per line.\n"
                "\n"
                "- The visible chat list comes back; with `query`, the chats that match it.",
                Chats,
                Act.LOOK,
                self._chats,
                agents=True,
                reads=True,
            ),
            Tool(
                "whatsapp_open",
                "Opens the WhatsApp chat with exactly this name.\n"
                "\n"
                "- The answer holds the header, a draft the composer holds and the last five "
                "messages.\n"
                "- A name that matches several chats answers the candidates.",
                Chat,
                Act.LOOK,
                self._open,
            ),
            Tool(
                "whatsapp_scroll",
                "Scrolls the WhatsApp chat list or the open chat by pages.\n"
                "\n"
                "- The answer holds the chat names or the messages now visible.",
                Scroll,
                Act.LOOK,
                self._scroll,
            ),
            Tool(
                "whatsapp_send",
                "Sends a WhatsApp message, one line or several, to the chat with exactly this "
                "name.\n"
                "\n"
                "- The first call, without `confirm`, returns the preview and a one-time code.\n"
                "- A second call with the same arguments and `confirm` set to the code sends.",
                Send,
                Act.SEND,
                self._send,
            ),
            Tool(
                "whatsapp_send_file",
                "Sends a file or a photo to the WhatsApp chat with exactly this name, through the "
                "plus "
                "button.\n"
                "\n"
                "- The file lies at a readable absolute path; a caption is optional.\n"
                "- The first call, without `confirm`, returns the preview and a one-time code.\n"
                "- A second call with the same arguments and `confirm` set to the code sends.",
                SendFile,
                Act.SEND,
                self._send_file,
            ),
            Tool(
                "whatsapp_call",
                "Starts a WhatsApp voice or video call with the chat of exactly this name.\n"
                "\n"
                "- The answer says that WhatsApp offers no such call when the chat has none.",
                Call,
                Act.JUDGED,
                self._call,
            ),
        ]

    async def _run(self, work: Callable[..., T], *args: Any) -> T:
        try:
            await self._gate.acquire()
        except asyncio.CancelledError:
            raise RuntimeError(BUSY) from None
        act = self._app.begin()
        self._working = asyncio.create_task(self._work(work, *args))
        self._working.add_done_callback(_ended)
        try:
            # The thread cannot be cancelled: the task lives on and frees the window when it ends.
            return await asyncio.shield(self._working)
        except asyncio.CancelledError:
            left = act.stop()
            raise RuntimeError(UNSURE.format(left=left) if left else STOPPED) from None

    async def _work(self, work: Callable[..., T], *args: Any) -> T:
        try:
            async with self._keeper.visit(BUNDLE):
                return await asyncio.to_thread(work, *args)
        finally:
            self._gate.release()

    async def _chats(self, args: Chats) -> str:
        if args.query:
            names = await self._run(self._app.search, args.query)
        else:
            names = await self._run(self._app.chats)
        return "\n".join(names) if names else "No chats."

    async def _open(self, args: Chat) -> str:
        def look() -> tuple[str, str, list[str]]:
            header = self._app.open(args.chat)
            return header, self._app.draft(), self._app.messages(RECENT)

        header, draft, recent = await self._run(look)
        lines = [f"Open chat: {header}"]
        if draft:
            lines.append(f"The composer holds the draft: «{draft}»")
        lines += ["Last messages:", *recent]
        return "\n".join(lines)

    async def _scroll(self, args: Scroll) -> str:
        scroll = self._app.scroll_chats if args.area == "chats" else self._app.scroll_messages
        seen = await self._run(scroll, args.direction, args.pages)
        return "\n".join(seen) if seen else "Nothing is visible."

    async def _send(self, args: Send) -> dict[str, Any]:
        chat, message = args.chat, args.message
        await self._run(self._app.open, chat)

        async def run() -> str:
            sent = await self._run(self._app.send_message, chat, message)
            return f"Sent to {chat}: {sent}"

        return await self._approval.send(
            "whatsapp_send",
            args.model_dump(),
            f"Send WhatsApp message to {chat}: «{message}»",
            run,
        )

    async def _send_file(self, args: SendFile) -> dict[str, Any]:
        chat, kind, caption = args.chat, args.kind, args.caption
        path = given_path(
            args.path, self._readable, "WhatsApp sends files from the readable folders"
        )
        if not os.path.isfile(path):
            raise ValueError(f"WhatsApp sends single files; {args.path} is a folder or missing.")
        readback = f"Send WhatsApp {kind} {os.path.basename(path)} to {chat}"
        if caption:
            readback += f" with caption «{caption}»"

        async def run() -> str:
            sent = await self._run(self._app.send_file, chat, path, kind, caption)
            return f"Sent {os.path.basename(path)} to {chat}: {sent}"

        await self._run(self._app.open, chat)
        return await self._approval.send("whatsapp_send_file", args.model_dump(), readback, run)

    async def _call(self, args: Call) -> str:
        def look() -> bool:
            self._app.open(args.chat)
            return self._app.call_available(args.kind)

        if not await self._run(look):
            return f"WhatsApp offers no {args.kind} call in {args.chat}."

        return await self._run(self._app.call, args.chat, args.kind)


def _ended(working: asyncio.Task):
    error = None if working.cancelled() else working.exception()
    if error is not None:
        logger.debug("WhatsApp act ended: {}", error)
