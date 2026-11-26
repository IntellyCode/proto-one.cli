import asyncio
import threading
import unicodedata
from collections.abc import Awaitable, Callable
from typing import Any

from loguru import logger

from jarvis.hotkeys.key_tap import OWN_EVENT
from jarvis.mac.clipboard import Clipboard
from jarvis.mac.front_app import FrontApp
from jarvis.mac.text_field import TextField
from jarvis.mac.text_insert import TextInsert

V_KEY = 9
DELETE_KEY = 51
AX_TIMEOUT_S = 0.5
CHUNK_UNITS = 20
TYPED_UNITS = 2000
CHUNK_PAUSE_S = 0.002
FINDER = "com.apple.finder"
NON_TEXT_ROLES = {
    "AXButton",
    "AXCheckBox",
    "AXRadioButton",
    "AXPopUpButton",
    "AXMenuButton",
    "AXList",
    "AXOutline",
    "AXTable",
    "AXBrowser",
    "AXMenu",
    "AXMenuBar",
    "AXMenuBarItem",
    "AXMenuItem",
    "AXImage",
    "AXSlider",
    "AXTabGroup",
    "AXToolbar",
    "AXWindow",
}
TYPED_BROWSERS = {
    "com.google.Chrome",
    "org.chromium.Chromium",
    "com.brave.Browser",
    "com.microsoft.edgemac",
    "company.thebrowser.Browser",
    "company.thebrowser.dia",
    "com.vivaldi.Vivaldi",
    "com.operasoftware.Opera",
    "ai.perplexity.comet",
}
LINE_BREAKS = "\n\r  \x85"
AX_ACCESS = (
    "Accessibility is off for the terminal app that runs the assistant; the owner turns it on in "
    "System Settings, Privacy & Security, Accessibility."
)


class TextTyper:
    """Puts text into the front app with native keyboard events and reports where it went.

    The front app is the owner of the frontmost on-screen window, read through `quartz`. The text
    goes onto the clipboard and in through Command-V, posted as Quartz keyboard events (the V key
    with the Command flag, down and up, to the session tap), while the app named in the call holds
    the front both before and after the clipboard write. A Chromium browser (`TYPED_BROWSERS`, its
    channels and web apps included) gets a text with no line break or control character of at
    most `TYPED_UNITS` UTF-16 units typed instead: keyboard events carrying the text in chunks of
    whole characters of at most `CHUNK_UNITS` units, posted to the browser's own process. Every
    event it posts carries `OWN_EVENT` as its source user data, so the key tap knows it. One
    typing, replace or copy runs at a time, and a call cancelled before its paste puts nothing
    in.

    Transcription reads the field with `focus`, puts each piece in with `insert` and rewrites
    the latest piece with `replace`. `focus` holds a piece back only where Accessibility clearly
    reports something other than text in focus: a focused element with a role of
    `NON_TEXT_ROLES`, or a Finder view. An editable answer, a web area, a group, no focused
    element, a timeout of `AX_TIMEOUT_S` and every other answer put the piece in. The
    Accessibility queries run off the event loop.
    """

    def __init__(self, ax: Any, apps: Any, quartz: Any, clipboard: Clipboard):
        self._ax = ax
        self._apps = apps
        self._quartz = quartz
        self._front = FrontApp(apps, quartz)
        self._clipboard = clipboard
        self._gate = asyncio.Lock()
        self._warned = False

    async def put(self, text: str, app: str) -> str:
        """Puts `text` into `app` and returns one line saying where it went."""
        return (await self._put(text, app))[1]

    async def put_front(self, text: str) -> str:
        """Puts `text` into the app in front now and returns one line saying where it went."""
        return (await self._put_front(text))[1]

    async def focus(self) -> TextField | None:
        """Returns the field in focus in the app in front, or None where no text goes in.

        None stands for no app in front, a missing Accessibility grant, which logs one WARNING,
        and a focus that is clearly no text.
        """
        front = self._front.current()
        if front is None:
            return None
        if not self._ax.AXIsProcessTrusted():
            if not self._warned:
                self._warned = True
                logger.warning("Transcription puts nothing in: {}", AX_ACCESS)
            return None
        field = TextField(
            app=front.localizedName(),
            bundle_id=str(front.bundleIdentifier() or ""),
            pid=front.processIdentifier(),
            element=None,
        )
        return await asyncio.to_thread(self._focused, field)

    async def insert(self, field: TextField, text: str) -> TextInsert | None:
        """Puts `text` into `field` after its selection and returns where it went.

        A non-empty selection collapses to its end first, so the text goes in after it; the
        text stays on the clipboard. Returns None, with nothing put in, when the field's app
        has left the front or the selection stays.
        """
        return await self._gated(lambda cancelled: self._insert(field, text, cancelled))

    async def replace(self, last: TextInsert, text: str) -> TextInsert | None:
        """Puts `text` in place of the text of `last` while the caret sits right after it.

        The field of `last` still holds the focus, with the caret and no selection at the end of
        its text. A field whose selected text Accessibility sets takes `text` there; every other
        field gets one backspace per character of `last` and then `text` the way `insert` puts
        it in. Returns the new insert, or None with the field left as it was.
        """
        return await self._gated(lambda cancelled: self._replace(last, text, cancelled))

    def _focused(self, field: TextField) -> TextField | None:
        ax = self._ax
        app = ax.AXUIElementCreateApplication(field.pid)
        ax.AXUIElementSetMessagingTimeout(app, AX_TIMEOUT_S)
        error, focused = ax.AXUIElementCopyAttributeValue(app, "AXFocusedUIElement", None)
        if error or focused is None:
            return field
        ax.AXUIElementSetMessagingTimeout(focused, AX_TIMEOUT_S)
        error, role = ax.AXUIElementCopyAttributeValue(focused, "AXRole", None)
        if not error and role is not None:
            role = str(role)
            if role in NON_TEXT_ROLES or (field.bundle_id == FINDER and role == "AXScrollArea"):
                return None
        return field.model_copy(update={"element": focused})

    async def _insert(
        self, field: TextField, text: str, cancelled: threading.Event
    ) -> TextInsert | None:
        kept, start = await asyncio.to_thread(self._caret_to_end, field.element)
        if not kept:
            return None
        pasted, _ = await self._paste(text, field.app, field.pid, field.bundle_id, cancelled)
        return TextInsert(field=field, start=start, text=text) if pasted else None

    async def _replace(
        self, last: TextInsert, text: str, cancelled: threading.Event
    ) -> TextInsert | None:
        field = last.field
        front = self._front.current()
        if last.start is None or front is None or front.processIdentifier() != field.pid:
            return None
        if not await asyncio.to_thread(self._caret_after, last) or cancelled.is_set():
            return None
        replaced = TextInsert(field=field, start=last.start, text=text)
        if await asyncio.to_thread(self._set_selected, last, text):
            logger.info("Typing into {}: replaced {} characters", field.app, len(last.text))
            return replaced
        to_pid = typed_browser(field.bundle_id) and typing_chunks(text) is not None
        for _ in last.text:
            for down in (True, False):
                event = self._quartz.CGEventCreateKeyboardEvent(None, DELETE_KEY, down)
                self._post(event, field.pid if to_pid else None)
        pasted, _ = await self._paste(text, field.app, field.pid, field.bundle_id, cancelled)
        return replaced if pasted else None

    def _caret_to_end(self, element: Any) -> tuple[bool, int | None]:
        selection = self._selection(element)
        if selection is None:
            return True, None
        location, length = selection
        if length == 0:
            return True, location
        moved = not self._set_range(element, location + length, 0)
        return moved, location + length

    def _caret_after(self, last: TextInsert) -> bool:
        now = self._focused(last.field)
        if now != last.field:
            return False
        return self._selection(now.element) == (last.start + _units(last.text), 0)

    def _set_selected(self, last: TextInsert, text: str) -> bool:
        ax = self._ax
        element = last.field.element
        error, settable = ax.AXUIElementIsAttributeSettable(element, "AXSelectedText", None)
        if error or not settable:
            return False
        if self._set_range(element, last.start, _units(last.text)):
            return False
        if ax.AXUIElementSetAttributeValue(element, "AXSelectedText", text):
            self._set_range(element, last.start + _units(last.text), 0)
            return False
        return True

    def _selection(self, element: Any) -> tuple[int, int] | None:
        ax = self._ax
        if element is None:
            return None
        error, value = ax.AXUIElementCopyAttributeValue(element, "AXSelectedTextRange", None)
        if error or value is None:
            return None
        known, (location, length) = ax.AXValueGetValue(value, ax.kAXValueCFRangeType, None)
        return (location, length) if known else None

    def _set_range(self, element: Any, location: int, length: int) -> int:
        ax = self._ax
        value = ax.AXValueCreate(ax.kAXValueCFRangeType, ax.CFRange(location, length))
        return ax.AXUIElementSetAttributeValue(element, "AXSelectedTextRange", value)

    async def _put_front(self, text: str) -> tuple[bool, str]:
        front = self._front.current()
        if front is None:
            return False, self._answer("", "No app is in front, so nothing went in.")
        return await self._put(text, front.localizedName())

    async def _put(self, text: str, app: str) -> tuple[bool, str]:
        front = self._front.current()
        if front is None:
            return False, self._answer(app, "No app is in front, so nothing went in.")
        name = front.localizedName()
        bundle = str(front.bundleIdentifier() or "")
        if app.strip().casefold() not in (name.casefold(), bundle.casefold()):
            return False, self._answer(
                name,
                f"The front app is now {name}, and the text was meant for {app}; nothing went in.",
            )
        if not self._ax.AXIsProcessTrusted():
            return False, self._answer(name, AX_ACCESS)
        pid = front.processIdentifier()
        return await self._gated(
            lambda cancelled: self._paste(text, name, pid, bundle, cancelled)
        )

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

    async def _paste(
        self, text: str, name: str, pid: int, bundle: str, cancelled: threading.Event
    ) -> tuple[bool, str]:
        if cancelled.is_set():
            return False, ""
        self._clipboard.put(text)
        now = self._front.current()
        if now is None or now.processIdentifier() != pid:
            changed = "no app" if now is None else now.localizedName()
            return False, self._answer(
                name, f"The front app changed to {changed} before the paste; nothing went in."
            )
        chunks = typing_chunks(text) if typed_browser(bundle) else None
        if chunks is not None:
            await self._type(chunks, pid)
            return True, self._answer(name, f"Typed {len(text)} characters into {name}.")
        self._command_v()
        return True, self._answer(name, f"Pasted {len(text)} characters into {name}.")

    def _command_v(self):
        quartz = self._quartz
        for down in (True, False):
            event = quartz.CGEventCreateKeyboardEvent(None, V_KEY, down)
            quartz.CGEventSetFlags(event, quartz.kCGEventFlagMaskCommand)
            self._post(event, None)

    async def _type(self, chunks: list[str], pid: int):
        quartz = self._quartz
        for chunk in chunks:
            for down in (True, False):
                event = quartz.CGEventCreateKeyboardEvent(None, 0, down)
                quartz.CGEventSetFlags(event, 0)
                quartz.CGEventKeyboardSetUnicodeString(event, _units(chunk), chunk)
                self._post(event, pid)
            await asyncio.sleep(CHUNK_PAUSE_S)

    def _post(self, event: Any, pid: int | None):
        quartz = self._quartz
        quartz.CGEventSetIntegerValueField(event, quartz.kCGEventSourceUserData, OWN_EVENT)
        if pid is None:
            quartz.CGEventPost(quartz.kCGSessionEventTap, event)
        else:
            quartz.CGEventPostToPid(pid, event)

    def _answer(self, name: str, line: str) -> str:
        logger.info("Typing into {}: {}", name, line)
        return line


def typed_browser(bundle: str) -> bool:
    """Returns whether `bundle` is a Chromium browser, its channels and web apps included."""
    return any(bundle == known or bundle.startswith(f"{known}.") for known in TYPED_BROWSERS)


def typing_chunks(text: str) -> list[str] | None:
    """Returns `text` in chunks of whole characters to type, or None where Command-V fits it.

    A text of one character, with a line break or a control character, or longer than
    `TYPED_UNITS` UTF-16 units goes in by Command-V. Each chunk holds at most `CHUNK_UNITS`
    units, and a single character left at the end joins the chunk before it.
    """
    if (
        len(text) < 2
        or _units(text) > TYPED_UNITS
        or any(character in LINE_BREAKS for character in text)
        or any(unicodedata.category(character) == "Cc" for character in text)
    ):
        return None
    chunks: list[list[str]] = []
    length = 0
    for character in text:
        size = _units(character)
        if not chunks or length + size > CHUNK_UNITS:
            chunks.append([])
            length = 0
        chunks[-1].append(character)
        length += size
    if len(chunks) > 1 and len(chunks[-1]) == 1 and len(chunks[-2]) > 1:
        chunks[-1].insert(0, chunks[-2].pop())
    return ["".join(chunk) for chunk in chunks]


def _units(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2
