import asyncio
import os
import threading
import unicodedata
from collections.abc import Callable
from typing import Any

from loguru import logger

from jarvis.mac.clipboard import Clipboard
from jarvis.mac.field_finder import AX_ACCESS, FieldFinder
from jarvis.mac.field_target import FieldTarget
from jarvis.mac.focus_keeper import FocusKeeper
from jarvis.mac.process_tree import ProcessTree

ON_CLIPBOARD = "The text is on the clipboard, ready for Command-V."
ONE_LINE_ROLES = frozenset({"AXTextField", "AXComboBox"})
SECURE = "AXSecureTextField"
TERMINALS = frozenset(
    {
        "com.apple.Terminal",
        "com.googlecode.iterm2",
        "dev.warp.Warp-Stable",
        "dev.warp.Warp",
        "com.mitchellh.ghostty",
        "net.kovidgoyal.kitty",
        "org.alacritty",
        "io.alacritty",
        "com.github.wez.wezterm",
        "co.zeit.hyper",
        "org.tabby",
        "com.raphaelamorim.rio",
        "com.termius-dmg.mac",
        "com.panic.Prompt3",
    }
)
TERMINAL_WORD = "terminal"
CALL_ENDED = "The call ended before the write, so the field stays as it was."


class TextTyper:
    """Writes text at the caret of the focused field of the front app through accessibility.

    The front app comes from `keeper`, its focused element from `finder`, and the write is
    checked by reading the field back. The text goes to the clipboard for a terminal, a code
    editor's terminal panel, an app in the assistant's own process tree, an unknown app, another
    app than the one named, a password field, an element that takes no typed text, a newline for
    a one-line field, a read that raises, and a write the read-back leaves unconfirmed. One
    typing or copy runs at a time; a call cancelled before its write writes nothing.
    """

    def __init__(
        self,
        finder: FieldFinder,
        clipboard: Clipboard,
        ax: Any,
        tree: ProcessTree,
        keeper: FocusKeeper,
    ):
        self._finder = finder
        self._clipboard = clipboard
        self._ax = ax
        self._tree = tree
        self._keeper = keeper
        self._gate = asyncio.Lock()

    async def put(self, text: str, app: str) -> str:
        """Types `text` into the focused field of `app` and returns where the text went."""
        front = await self._keeper.front()
        return await self._gated(lambda cancelled: self._insert(text, app, front, cancelled))

    async def copy(self, text: str):
        """Puts `text` on the clipboard in its turn at the gate."""
        await self._gated(lambda cancelled: cancelled.is_set() or self._clipboard.put(text))

    async def _gated(self, work: Callable[[threading.Event], Any]) -> Any:
        await self._gate.acquire()
        cancelled = threading.Event()
        future = asyncio.ensure_future(asyncio.to_thread(work, cancelled))
        try:
            result = await asyncio.shield(future)
        except asyncio.CancelledError:
            cancelled.set()
            future.add_done_callback(self._release)
            raise
        except BaseException:
            self._gate.release()
            raise
        self._gate.release()
        return result

    def _release(self, work: asyncio.Future):
        if not work.cancelled():
            work.exception()
        self._gate.release()

    def _insert(
        self, text: str, app: str, front: tuple[int, str] | None, cancelled: threading.Event
    ) -> str:
        line, fallback = self._write(text, app, front, cancelled)
        if fallback and not cancelled.is_set():
            self._clipboard.put(text)
            line = f"{line} {ON_CLIPBOARD}"
        return line

    def _write(
        self, text: str, app: str, front: tuple[int, str] | None, cancelled: threading.Event
    ) -> tuple[str, bool]:
        if front is None:
            return "No app is in front.", True
        try:
            if not self._finder.trusted():
                return AX_ACCESS, True
            target = self._finder.find(*front)
            hosts = self._tree.lineage(os.getpid())
        except Exception as failure:
            return f"The focused field is unreadable ({failure}).", True
        refusal = self._refusal(target, app, text, hosts)
        if refusal is not None:
            return self._answer(target, refusal, True)
        if cancelled.is_set():
            return self._answer(target, CALL_ENDED, False)
        error = self._ax.AXUIElementSetAttributeValue(
            target.element, self._ax.kAXSelectedTextAttribute, text
        )
        after = self._finder.value(target.element)
        typed = after is not None and _plain(text) in _plain(after)
        if error == self._ax.kAXErrorSuccess and typed:
            return self._answer(target, f"Typed {len(text)} characters into {target.app}.", False)
        return self._answer(
            target, f"{target.app} shows the write unconfirmed; check the field before pasting.",
            True,
        )

    def _refusal(
        self, target: FieldTarget, app: str, text: str, hosts: list[int]
    ) -> str | None:
        if not target.bundle_id:
            return f"{target.app or 'The front app'} has an unknown bundle id."
        if (
            target.bundle_id in TERMINALS
            or TERMINAL_WORD in target.label.casefold()
            or target.pid in hosts
        ):
            return f"{target.app} is a terminal or runs the assistant, where typed text runs."
        named = (target.app.strip().casefold(), target.bundle_id.casefold())
        if app.strip().casefold() not in named:
            return f"The front app is now {target.app}, and the text was meant for {app}."
        if not target.known:
            return f"The focused element in {target.app} has an unreadable role."
        if SECURE in (target.role, target.subrole):
            return f"The focused field in {target.app} is a password field."
        if (
            target.element is None
            or not target.settable
            or (target.role in ONE_LINE_ROLES and "\n" in text)
        ):
            return f"The focused element in {target.app} takes this text by paste."
        return None

    def _answer(self, target: FieldTarget, line: str, fallback: bool) -> tuple[str, bool]:
        logger.info("Typing into {} ({}/{}): {}", target.app, target.role, target.subrole, line)
        return line, fallback


def _plain(text: str) -> str:
    return unicodedata.normalize("NFC", text.replace("\r\n", "\n").replace("\r", "\n"))
