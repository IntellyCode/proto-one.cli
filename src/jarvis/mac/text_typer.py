import asyncio
import threading
from collections.abc import Awaitable, Callable
from typing import Any

from loguru import logger

from jarvis.mac.clipboard import Clipboard
from jarvis.mac.osa_error import OsaError
from jarvis.mac.osa_runner import OsaRunner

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
    """Pastes text into the front app with Command-V and reports where it went.

    The front app is the owner of the frontmost on-screen window, read through `quartz`. The text
    goes onto the clipboard and Command-V pastes it, while the app named in the call holds the
    front both before and after the clipboard write. One typing or copy runs at a time, and a call
    cancelled before its paste pastes nothing.
    """

    def __init__(self, ax: Any, apps: Any, quartz: Any, clipboard: Clipboard, runner: OsaRunner):
        self._ax = ax
        self._apps = apps
        self._quartz = quartz
        self._clipboard = clipboard
        self._runner = runner
        self._gate = asyncio.Lock()

    async def put(self, text: str, app: str) -> str:
        """Pastes `text` into `app` and returns one line saying where it went."""
        front = self._front()
        if front is None:
            return self._answer(app, "No app is in front, so nothing went in.")
        name = front.localizedName()
        if app.strip().casefold() not in (name.casefold(), front.bundleIdentifier().casefold()):
            return self._answer(
                name,
                f"The front app is now {name}, and the text was meant for {app}; "
                "nothing went in.",
            )
        if not self._ax.AXIsProcessTrusted():
            return self._answer(name, AX_ACCESS)
        pid = front.processIdentifier()
        return await self._gated(lambda cancelled: self._paste(text, name, pid, cancelled))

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

    async def _paste(self, text: str, name: str, pid: int, cancelled: threading.Event) -> str:
        if cancelled.is_set():
            return ""
        self._clipboard.put(text)
        now = self._front()
        if now is None or now.processIdentifier() != pid:
            changed = "no app" if now is None else now.localizedName()
            return self._answer(
                name, f"The front app changed to {changed} before the paste; nothing went in."
            )
        try:
            await self._runner.jxa(PASTE, timeout_s=PASTE_TIMEOUT_S)
        except (OsaError, TimeoutError) as error:
            return self._answer(name, f"The Command-V into {name} failed ({error}).")
        return self._answer(name, f"Pasted {len(text)} characters into {name}.")

    def _front(self) -> Any:
        """Returns the running app that owns the frontmost on-screen window, or None."""
        quartz = self._quartz
        windows = quartz.CGWindowListCopyWindowInfo(
            quartz.kCGWindowListOptionOnScreenOnly | quartz.kCGWindowListExcludeDesktopElements,
            quartz.kCGNullWindowID,
        )
        for window in windows:
            if window.get(quartz.kCGWindowLayer) == 0:
                pid = window[quartz.kCGWindowOwnerPID]
                return self._apps.NSRunningApplication.runningApplicationWithProcessIdentifier_(pid)
        return None

    def _answer(self, name: str, line: str) -> str:
        logger.info("Typing into {}: {}", name, line)
        return line
