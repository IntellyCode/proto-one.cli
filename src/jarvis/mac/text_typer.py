import asyncio
import threading
from collections.abc import Awaitable, Callable
from typing import Any

from loguru import logger

from jarvis.mac.clipboard import Clipboard
from jarvis.mac.focus_keeper import FocusKeeper
from jarvis.mac.osa_error import OsaError
from jarvis.mac.osa_runner import OsaRunner

AX_TIMEOUT_S = 2.0
PASTE_TIMEOUT_S = 3.0
PASTE = (
    'function run(a){Application("System Events").keystroke("v", '
    '{using:"command down"});return "ok"}'
)
AX_ACCESS = (
    "Accessibility is off for the terminal app that runs the assistant; the owner turns it on in "
    "System Settings, Privacy & Security, Accessibility."
)


class TextTyper:
    """Writes text at the caret of the front app's focused field and reports where it went.

    The front app comes from `keeper`, and its field takes the write through accessibility. A
    write that changes the field's value types the text; an unconfirmed write pastes the text
    with Command-V into the app that holds the front. One typing or copy runs at a time, and a
    call cancelled before its write writes nothing and pastes nothing.
    """

    def __init__(
        self,
        ax: Any,
        apps: Any,
        clipboard: Clipboard,
        keeper: FocusKeeper,
        runner: OsaRunner,
    ):
        self._ax = ax
        self._apps = apps
        self._clipboard = clipboard
        self._keeper = keeper
        self._runner = runner
        self._gate = asyncio.Lock()

    async def put(self, text: str, app: str) -> str:
        """Types or pastes `text` into `app` and returns one line saying where it went."""
        front = await self._keeper.front()
        if front is None:
            return self._answer(app, "No app is in front, so nothing went in.")
        name = self._name(front[0])
        named = (name.casefold(), front[1].casefold())
        if app.strip().casefold() not in named:
            return self._answer(
                name,
                f"The front app is now {name}, and the text was meant for {app}; "
                "nothing went in.",
            )
        if not self._ax.AXIsProcessTrusted():
            return self._answer(name, AX_ACCESS)
        return await self._gated(lambda cancelled: self._insert(text, name, front, cancelled))

    async def copy(self, text: str):
        """Puts `text` on the clipboard in its turn at the gate."""
        await self._gated(lambda cancelled: self._copy(text, cancelled))

    async def _copy(self, text: str, cancelled: threading.Event):
        if not cancelled.is_set():
            self._clipboard.put(text)

    async def _gated(self, work: Callable[[threading.Event], Awaitable[Any]]) -> Any:
        await self._gate.acquire()
        cancelled = threading.Event()
        task = asyncio.ensure_future(work(cancelled))
        try:
            result = await asyncio.shield(task)
        except asyncio.CancelledError:
            cancelled.set()
            task.add_done_callback(self._release)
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

    async def _insert(
        self, text: str, name: str, front: tuple[int, str], cancelled: threading.Event
    ) -> str:
        typed = False
        if not cancelled.is_set():
            typed = await asyncio.to_thread(self._write, front[0], text)
        if cancelled.is_set():
            return ""
        if typed:
            return self._answer(name, f"Typed {len(text)} characters into {name}.")
        self._clipboard.put(text)
        now = await self._keeper.front()
        if now is None:
            return self._answer(name, "No app is in front, so nothing went in.")
        if now[0] != front[0]:
            changed = self._name(now[0])
            return self._answer(
                name, f"The front app changed to {changed} before the paste; nothing went in."
            )
        try:
            await self._runner.jxa(PASTE, timeout_s=PASTE_TIMEOUT_S)
        except (OsaError, TimeoutError) as error:
            return self._answer(name, f"The Command-V into {name} failed ({error}).")
        return self._answer(name, f"Pasted {len(text)} characters into {name}.")

    def _write(self, pid: int, text: str) -> bool:
        """Sets the selected text of the app's focused field and confirms the value changed."""
        ax = self._ax
        try:
            app = ax.AXUIElementCreateApplication(pid)
            ax.AXUIElementSetMessagingTimeout(app, AX_TIMEOUT_S)
            error, field = ax.AXUIElementCopyAttributeValue(
                app, ax.kAXFocusedUIElementAttribute, None
            )
            if error != ax.kAXErrorSuccess or field is None:
                return False
            error, before = ax.AXUIElementCopyAttributeValue(field, ax.kAXValueAttribute, None)
            if error != ax.kAXErrorSuccess or not isinstance(before, str):
                return False
            error = ax.AXUIElementSetAttributeValue(field, ax.kAXSelectedTextAttribute, text)
            if error != ax.kAXErrorSuccess:
                return False
            error, after = ax.AXUIElementCopyAttributeValue(field, ax.kAXValueAttribute, None)
            return error == ax.kAXErrorSuccess and isinstance(after, str) and after != before
        except Exception:
            return False

    def _name(self, pid: int) -> str:
        """Returns the display name of the running app `pid`."""
        return self._apps.NSRunningApplication.runningApplicationWithProcessIdentifier_(
            pid
        ).localizedName()

    def _answer(self, name: str, line: str) -> str:
        logger.info("Typing into {}: {}", name, line)
        return line
