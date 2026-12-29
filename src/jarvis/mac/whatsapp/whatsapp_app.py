import subprocess
import time
from collections.abc import Callable, Iterator
from typing import Any

from loguru import logger

from jarvis.contracts.ports.clipboard_port import ClipboardPort
from jarvis.mac.access_error import AX_ACCESS
from jarvis.mac.app_launcher import POLL_S
from jarvis.mac.front_app import FrontApp
from jarvis.mac.osa_runner import TIMEOUT_S
from jarvis.mac.running_app import RunningApp
from jarvis.mac.whatsapp import BUNDLE
from jarvis.mac.whatsapp.window_act import WindowAct

WAIT_S = 5.0
PAGE_LINES = 15
DEPTH = 20
CANDIDATES = 10
OPEN = ["open", "-b", BUNDLE]
FRONT = [
    "osascript",
    "-l",
    "JavaScript",
    "-e",
    'Application("System Events").processes.whose({bundleIdentifier:"' + BUNDLE + '"})'
    "[0].frontmost=true",
]
KEY_A, KEY_V, KEY_G, KEY_DELETE, KEY_RETURN, KEY_ESCAPE = 0, 9, 5, 51, 36, 53
BUBBLE = "WAMessageBubbleTableViewCell"
SEND_BUTTON = "ChatBar_SendButton"
COMPOSER = "ChatBar_ComposerTextView"
SEARCH_FIELD = "TokenizedSearchBar_TextView"
PREVIEW_SEND = "WAMultiSendBottomBarView_SendButton"
CHIP = "WAMultiSendBottomBarView_AudienceSelector_ContactChip"
ATTACH_ITEMS = {
    "file": "WAActionSheetController_Document",
    "photo": "WAActionSheetController_PhotoLibrary",
}
CALL_ITEMS = {"voice": "Voice Call", "video": "Video Call"}
INVISIBLE = dict.fromkeys(map(ord, "‎‪‬"))


def clean(value: str | None) -> str:
    """Returns `value` without WhatsApp's invisible direction marks, trimmed."""
    return (value or "").translate(INVISIBLE).strip()


class WhatsAppApp:
    """Drives the WhatsApp desktop window through the Accessibility API, synchronously.

    `ax` is `ApplicationServices`, `apps` is `AppKit`, `quartz` is `Quartz` and `clipboard` holds
    the text that Command-V pastes. Waits poll every `poll_s` seconds for up to `WAIT_S`, and the
    `open` and System Events children stop after `timeout_s` seconds with a `RuntimeError`. Every
    act brings WhatsApp to the front first, through AppKit and System Events, raises its main
    window, and posts keys only while it holds the front. A composer that takes no focus gets the
    raise once more. A step that fails raises `RuntimeError` with a plain sentence; `open` raises
    `ValueError` when no chat carries the exact name, listing the closest candidates; the chat
    header decides whether a row needs its press and whether a pressed row took effect; a row
    that leaves the header unchanged hands over to the search. Reading the chat list first
    leaves the search mode. Chat rows are read by name only: last message
    previews and message search results stay unread.

    One act works the window at a time: `begin` returns its `WindowAct`, which stops it from
    another thread before its next step.
    """

    def __init__(
        self,
        ax: Any,
        apps: Any,
        quartz: Any,
        clipboard: ClipboardPort,
        poll_s: float = POLL_S,
        timeout_s: float = TIMEOUT_S,
    ):
        self._ax = ax
        self._apps = apps
        self._quartz = quartz
        self._front = FrontApp(apps, quartz)
        self._app = RunningApp(apps, BUNDLE)
        self._clipboard = clipboard
        self._poll_s = poll_s
        self._timeout_s = timeout_s
        self._source = quartz.CGEventSourceCreate(quartz.kCGEventSourceStateHIDSystemState)
        self._act = WindowAct()

    def begin(self) -> WindowAct:
        """Returns the act that the calls from here on belong to."""
        self._act = WindowAct()
        return self._act

    def chats(self) -> list[str]:
        """Returns the visible chat names in list order, the open chat included."""
        self._browse()
        return [name for name, _ in self._rows()]

    def search(self, query: str) -> list[str]:
        """Returns the names of the chats that match `query` and clears the search."""
        self._activate()
        self._type_search(query)
        try:
            return [name for name, _ in self._results()]
        finally:
            self._clear_search()

    def open(self, name: str) -> str:
        """Opens the chat named exactly `name` and returns the header it shows."""
        self._browse()
        rows = self._rows()
        for row, element in rows:
            if row == name:
                if self._header() == name:
                    return name
                self._press(element)
                if self._until(lambda: self._header() == name):
                    return name
        names = [row for row, _ in rows]
        self._type_search(name)
        try:
            results = self._results()
            for result, element in results:
                if result == name:
                    self._press(element)
                    return self._shows(name)
            names += [result for result, _ in results]
        finally:
            self._clear_search()
        raise ValueError(_missing(name, names))

    def draft(self) -> str:
        """Returns the composer's text, empty when the composer holds none."""
        value = self._attr(self._need(COMPOSER, "composer"), "AXValue")
        return "" if value is None else str(value)

    def messages(self, n: int) -> list[str]:
        """Returns the descriptions of the last `n` message bubbles of the open chat."""
        return self._bubbles()[-n:]

    def scroll_chats(self, direction: str, pages: int) -> list[str]:
        """Scrolls the chat list `pages` pages `direction` (up or down); returns the names."""
        self._browse()
        table = self._need("ChatListView_TableView", "chat list")
        action = "AXScrollUpByPage" if direction == "up" else "AXScrollDownByPage"
        for _ in range(pages):
            self._check(self._ax.AXUIElementPerformAction(table, action))
            self._pause(2)
        return [name for name, _ in self._rows()]

    def scroll_messages(self, direction: str, pages: int) -> list[str]:
        """Scrolls the open chat `pages` pages `direction` (up or down); returns its bubbles."""
        self._activate()
        table = self._need("ChatMessagesTableView", "message list")
        position = self._value(table, "AXPosition", self._ax.kAXValueCGPointType)
        size = self._value(table, "AXSize", self._ax.kAXValueCGSizeType)
        centre = self._quartz.CGPointMake(position.x + size.width / 2, position.y + size.height / 2)
        lines = PAGE_LINES if direction == "up" else -PAGE_LINES
        for _ in range(pages):
            self._require_front()
            event = self._quartz.CGEventCreateScrollWheelEvent(
                None, self._quartz.kCGScrollEventUnitLine, 1, lines
            )
            self._quartz.CGEventSetLocation(event, centre)
            self._quartz.CGEventPost(self._quartz.kCGHIDEventTap, event)
            self._pause(2)
        return self._bubbles()

    def type_message(self, text: str) -> str:
        """Pastes `text` into the composer and returns the composer's text."""
        self._activate()
        self._paste_into(COMPOSER, text)
        self._until(lambda: self.draft() == text)
        return self.draft()

    def press_send(self):
        """Presses the composer's send button."""
        button = self._need(SEND_BUTTON, "send button")
        self._act.leave("the message may have gone out")
        self._press(button)

    def send_message(self, name: str, text: str) -> str:
        """Sends `text` to the chat `name` and returns the description of the new bubble."""
        self.open(name)
        held = self.draft()
        if held:
            raise RuntimeError(f"The chat {name} holds the draft «{held}»; nothing was typed.")
        typed = self.type_message(text)
        if typed != text:
            self._clear_composer()
            raise RuntimeError(
                f"The composer holds «{typed}» where «{text}» was due; nothing sent."
            )
        before = self._bubbles()
        self._shows(name)
        self.press_send()
        if not self._until(lambda: self.draft() == "" and self._grew(before)):
            raise RuntimeError(f"WhatsApp shows no sent message in {name}.")
        return self._bubbles()[-1]

    def send_file(self, name: str, path: str, kind: str, caption: str) -> str:
        """Sends the file at `path` to the chat `name` through the plus button.

        `kind` is `file` or `photo`; `caption` goes under it when given. Returns the description
        of the new bubble. A failure closes the attach menu, the panel and the preview.
        """
        self.open(name)
        before = self._bubbles()
        try:
            self._press(self._need("ChatBar_AttachMediaButton", "attach button"))
            self._press(self._need(ATTACH_ITEMS[kind], "attach menu"))
            self._need("open-panel", "file panel")
            self._pause(2)
            self._key(KEY_G, self._cmd() | self._quartz.kCGEventFlagMaskShift)
            field = self._paste_into("PathTextField", path, select_all=True)
            self._pause(4)
            if self._attr(field, "AXValue") != path:
                raise RuntimeError(f"WhatsApp's path field holds another path than {path}.")
            self._key(KEY_RETURN)
            if not self._until(lambda: self._find("GoToWindow") is None):
                raise RuntimeError("WhatsApp's go-to sheet stays open.")
            ok = self._until(lambda: self._enabled("OKButton"))
            if ok is None:
                raise RuntimeError(f"WhatsApp's file panel offers no file at {path}.")
            self._press(ok)
            chip = self._need(CHIP, "audience chip")
            shown = clean(self._attr(chip, "AXDescription"))
            if shown != name:
                raise RuntimeError(f"WhatsApp addresses the file to {shown} where {name} is due.")
            if caption:
                field = self._paste_into("CaptionBar_TextView", caption)
                if not self._until(lambda: self._attr(field, "AXValue") == caption):
                    raise RuntimeError("WhatsApp's caption differs from the one given.")
            button = self._need(PREVIEW_SEND, "preview send button")
            self._act.leave("the file may have gone out")
            self._press(button)
            if not self._until(lambda: self._find(PREVIEW_SEND) is None and self._grew(before)):
                raise RuntimeError(f"WhatsApp shows no sent file in {name}.")
        except Exception:
            self._cancel()
            raise
        return self._bubbles()[-1]

    def call_available(self, kind: str) -> bool:
        """Returns whether WhatsApp offers a `voice` or `video` call in the open chat."""
        self._activate()
        return bool(self._attr(self._menu_item(kind), "AXEnabled"))

    def call(self, name: str, kind: str) -> str:
        """Starts a `voice` or `video` call with the chat `name`."""
        self.open(name)
        item = self._menu_item(kind)
        if not self._attr(item, "AXEnabled"):
            raise RuntimeError(f"WhatsApp offers no {kind} call in {name}.")
        self._act.leave("the call may have started")
        self._press(item)
        logger.info("WhatsApp {} call started", kind)
        return f"Started a WhatsApp {kind} call with {name}."

    def _activate(self):
        self._act.step()
        if not self._ax.AXIsProcessTrusted():
            raise RuntimeError(AX_ACCESS)
        if self._window() is None:
            self._spawn(OPEN)
        else:
            self._running().activateWithOptions_(self._apps.NSApplicationActivateIgnoringOtherApps)
        self._spawn(FRONT)
        if not self._until(lambda: self._window() is not None and self._is_front()):
            raise RuntimeError("WhatsApp's window is out of reach.")
        self._raise_window()

    def _browse(self):
        self._activate()
        field = self._need(SEARCH_FIELD, "search field")
        if self._attr(field, "AXFocused"):
            self._key(KEY_ESCAPE)
            if not self._until(lambda: not self._attr(field, "AXFocused")):
                raise RuntimeError("WhatsApp's search stays open.")

    def _spawn(self, command: list[str]):
        self._act.step()
        try:
            subprocess.run(command, check=False, capture_output=True, timeout=self._timeout_s)
        except subprocess.TimeoutExpired as error:
            raise RuntimeError(
                f"{command[0]} ran past {self._timeout_s:g} s; WhatsApp stays as it was."
            ) from error

    def _raise(self):
        self._spawn(FRONT)
        self._raise_window()

    def _raise_window(self):
        window = self._window()
        if window is not None:
            self._ax.AXUIElementPerformAction(window, "AXRaise")
            self._ax.AXUIElementSetAttributeValue(window, "AXMain", True)

    def _running(self) -> Any:
        return self._app.current()

    def _is_front(self) -> bool:
        front = self._front.current()
        return front is not None and front.bundleIdentifier() == BUNDLE

    def _require_front(self):
        self._act.step()
        if not self._is_front():
            raise RuntimeError("WhatsApp lost the front; nothing more was sent to it.")

    def _app_element(self) -> Any:
        return self._ax.AXUIElementCreateApplication(self._running().processIdentifier())

    def _window(self) -> Any:
        running = self._running()
        if running is None:
            return None
        element = self._ax.AXUIElementCreateApplication(running.processIdentifier())
        for window in self._attr(element, "AXWindows") or []:
            if self._attr(window, "AXIdentifier") == "SceneWindow":
                return window
        return None

    def _attr(self, element: Any, name: str) -> Any:
        error, value = self._ax.AXUIElementCopyAttributeValue(element, name, None)
        return value if error == self._ax.kAXErrorSuccess else None

    def _value(self, element: Any, name: str, kind: Any) -> Any:
        return self._ax.AXValueGetValue(self._attr(element, name), kind, None)[1]

    def _walk(self, element: Any, depth: int = 0) -> Iterator[Any]:
        yield element
        if depth < DEPTH:
            for child in self._attr(element, "AXChildren") or []:
                if self._attr(child, "AXRole") != "AXMenuBar":
                    yield from self._walk(child, depth + 1)

    def _find(self, identifier: str) -> Any:
        window = self._window()
        if window is None:
            return None
        for element in self._walk(window):
            if self._attr(element, "AXIdentifier") == identifier:
                return element
        return None

    def _find_all(self, identifier: str) -> list[Any]:
        window = self._window()
        if window is None:
            return []
        return [e for e in self._walk(window) if self._attr(e, "AXIdentifier") == identifier]

    def _need(self, identifier: str, label: str) -> Any:
        element = self._until(lambda: self._find(identifier))
        if element is None:
            raise RuntimeError(f"WhatsApp's {label} is out of reach.")
        return element

    def _enabled(self, identifier: str) -> Any:
        element = self._find(identifier)
        return element if element is not None and self._attr(element, "AXEnabled") else None

    def _until(self, check: Callable[[], Any]) -> Any:
        end = time.monotonic() + WAIT_S
        while True:
            self._act.step()
            result = check()
            if result or time.monotonic() >= end:
                return result
            time.sleep(self._poll_s)

    def _focused(self, element: Any, label: str):
        try:
            self._press(element)
        except RuntimeError:
            logger.debug("WhatsApp {} offers no AXPress", label)
        self._ax.AXUIElementSetAttributeValue(element, "AXFocused", True)
        if not self._until(lambda: self._attr(element, "AXFocused")):
            self._raise()
            self._ax.AXUIElementSetAttributeValue(element, "AXFocused", True)
            if not self._until(lambda: self._attr(element, "AXFocused")):
                raise RuntimeError(f"WhatsApp's {label} takes no focus; nothing was typed.")
        self._pause(1)

    def _pause(self, polls: int):
        time.sleep(self._poll_s * polls)

    def _press(self, element: Any):
        self._act.step()
        self._check(self._ax.AXUIElementPerformAction(element, "AXPress"))

    def _check(self, error: int):
        if error != self._ax.kAXErrorSuccess:
            raise RuntimeError(f"WhatsApp refused an action (accessibility error {error}).")

    def _cmd(self) -> int:
        return self._quartz.kCGEventFlagMaskCommand

    def _key(self, code: int, flags: int = 0):
        self._require_front()
        for down in (True, False):
            event = self._quartz.CGEventCreateKeyboardEvent(self._source, code, down)
            self._quartz.CGEventSetFlags(event, flags)
            self._quartz.CGEventPost(self._quartz.kCGHIDEventTap, event)
            time.sleep(self._poll_s / 5)

    def _paste_into(self, identifier: str, text: str, select_all: bool = False) -> Any:
        element = self._need(identifier, identifier)
        self._focused(element, identifier)
        self._act.step()
        self._clipboard.put(text)
        if select_all:
            self._key(KEY_A, self._cmd())
        self._key(KEY_V, self._cmd())
        return element

    def _clear_composer(self):
        composer = self._need(COMPOSER, "composer")
        self._focused(composer, "composer")
        self._key(KEY_A, self._cmd())
        self._key(KEY_DELETE)

    def _rows(self) -> list[tuple[str, Any]]:
        table = self._need("ChatListView_TableView", "chat list")
        rows = []
        for element in self._attr(table, "AXChildren") or []:
            role = self._attr(element, "AXRole")
            if self._attr(element, "AXIdentifier") is None and role in ("AXButton", "AXStaticText"):
                name = clean(self._attr(element, "AXDescription"))
                if name:
                    rows.append((name, element))
        return rows

    def _type_search(self, query: str):
        field = self._need(SEARCH_FIELD, "search field")
        self._press(field)
        self._focused(field, "search field")
        self._act.step()
        self._clipboard.put(query)
        self._key(KEY_A, self._cmd())
        self._key(KEY_V, self._cmd())

    def _results(self) -> list[tuple[str, Any]]:
        found = self._until(lambda: self._find_all("ChatListSearchView_ChatResult"))
        return [(clean(self._attr(e, "AXDescription")), e) for e in found]

    def _clear_search(self):
        field = self._need(SEARCH_FIELD, "search field")
        self._press(field)
        self._focused(field, "search field")
        self._key(KEY_A, self._cmd())
        self._key(KEY_DELETE)
        self._pause(2)
        self._key(KEY_ESCAPE)
        self._pause(2)

    def _header(self) -> str:
        header = self._find("NavigationBar_HeaderViewButton")
        return "" if header is None else clean(self._attr(header, "AXDescription"))

    def _shows(self, name: str) -> str:
        if not self._until(lambda: self._header() == name):
            raise RuntimeError(f"WhatsApp shows the chat {self._header()} where {name} is due.")
        return name

    def _bubbles(self) -> list[str]:
        table = self._need("ChatMessagesTableView", "message list")
        return [
            clean(self._attr(element, "AXDescription"))
            for element in self._attr(table, "AXChildren") or []
            if self._attr(element, "AXIdentifier") == BUBBLE
        ]

    def _grew(self, before: list[str]) -> bool:
        now = self._bubbles()
        return len(now) > len(before) or now[-1:] != before[-1:]

    def _cancel(self):
        window = self._window()
        for element in [] if window is None else self._walk(window):
            if self._attr(element, "AXRole") == "AXPopover":
                self._ax.AXUIElementPerformAction(element, "AXCancel")
                self._pause(2)
                break
        for identifier in ("MultiSend_BackButton", "CancelButton"):
            element = self._find(identifier)
            if element is not None:
                self._ax.AXUIElementPerformAction(element, "AXPress")
                self._pause(2)

    def _menu_item(self, kind: str) -> Any:
        bar = self._attr(self._app_element(), "AXMenuBar")
        for top in self._attr(bar, "AXChildren") or []:
            if clean(self._attr(top, "AXTitle")) == "Chat":
                for element in self._walk(top):
                    if clean(self._attr(element, "AXTitle")) == CALL_ITEMS[kind]:
                        return element
        raise RuntimeError("WhatsApp's Chat menu is out of reach.")


def _missing(name: str, names: list[str]) -> str:
    close = list(dict.fromkeys(n for n in names if name.casefold() in n.casefold()))[:CANDIDATES]
    if close:
        return f"No chat is named {name}; candidates: {', '.join(close)}."
    return f"No chat matches {name}."
