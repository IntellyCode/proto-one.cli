# ruff: noqa: N802, N815, D102
from collections.abc import Callable
from types import SimpleNamespace
from typing import Any

MARK = "‎"
CMD = 1 << 20
SHIFT = 1 << 17
COMPOSER = "ChatBar_ComposerTextView"
SEND = "ChatBar_SendButton"
CHIP = "WAMultiSendBottomBarView_AudienceSelector_ContactChip"


class El:
    """A fake accessibility element: attributes, children and a press handler."""

    def __init__(
        self,
        role: str = "AXGroup",
        ident: str | None = None,
        desc: str | None = None,
        value: Any = None,
        title: str | None = None,
        enabled: bool | None = None,
        press: Callable[[], None] | None = None,
        children: list["El"] | None = None,
    ):
        self.attrs: dict[str, Any] = {"AXRole": role}
        for key, item in (
            ("AXIdentifier", ident),
            ("AXDescription", desc),
            ("AXValue", value),
            ("AXTitle", title),
            ("AXEnabled", enabled),
        ):
            if item is not None:
                self.attrs[key] = item
        self.children = children or []
        self.press = press
        self.actions: list[str] = []


class FakeAX:
    """Stand-in for `ApplicationServices` over a `World`."""

    kAXErrorSuccess = 0
    kAXValueCGPointType = "point"
    kAXValueCGSizeType = "size"

    def __init__(self, world: "World"):
        self.world = world
        self.trusted = True

    def AXIsProcessTrusted(self) -> bool:
        return self.trusted

    def AXUIElementCreateApplication(self, pid: int) -> El:
        return self.world.app

    def AXUIElementCopyAttributeValue(self, element: El, name: str, _: Any) -> tuple[int, Any]:
        if element is self.world.app and name == "AXWindows":
            return 0, [self.world.window] if self.world.window_open else []
        if name == "AXChildren":
            return 0, list(element.children)
        if name == "AXFocused":
            return 0, element is self.world.focused
        if name in element.attrs:
            return 0, element.attrs[name]
        return 1, None

    def AXUIElementPerformAction(self, element: El, action: str) -> int:
        element.actions.append(action)
        if action == "AXPress" and element.press is not None:
            element.press()
        if action == "AXRaise":
            self.world.raised = True
        return 0

    def AXUIElementSetAttributeValue(self, element: El, name: str, value: Any) -> int:
        if name == "AXFocused" and value:
            if self.world.raised or not self.world.focus_needs_raise:
                self.world.focused = element
        else:
            element.attrs[name] = value
        return 0

    def AXValueGetValue(self, value: Any, kind: str, _: Any) -> tuple[bool, Any]:
        return True, value


class FakeQuartz:
    """Stand-in for `Quartz` that hands every posted key to the `World`."""

    kCGEventSourceStateHIDSystemState = 1
    kCGHIDEventTap = 0
    kCGScrollEventUnitLine = 1
    kCGEventFlagMaskCommand = CMD
    kCGEventFlagMaskShift = SHIFT
    kCGWindowListOptionOnScreenOnly = 1
    kCGWindowListExcludeDesktopElements = 16
    kCGNullWindowID = 0
    kCGWindowLayer = "layer"
    kCGWindowOwnerPID = "pid"

    def __init__(self, world: "World"):
        self.world = world

    def CGWindowListCopyWindowInfo(self, options: int, window: int) -> list[dict]:
        pid = 7 if self.world.front else 8
        return [{"layer": 3, "pid": 9}, {"layer": 0, "pid": pid}, {"layer": 0, "pid": 7}]

    def CGEventSourceCreate(self, state: int) -> str:
        return "source"

    def CGEventCreateKeyboardEvent(self, source: str, code: int, down: bool) -> dict:
        return {"code": code, "down": down, "flags": 0}

    def CGEventSetFlags(self, event: dict, flags: int):
        event["flags"] = flags

    def CGEventCreateScrollWheelEvent(self, source: Any, unit: int, count: int, lines: int) -> dict:
        return {"scroll": lines}

    def CGPointMake(self, x: float, y: float) -> SimpleNamespace:
        return SimpleNamespace(x=x, y=y)

    def CGEventSetLocation(self, event: dict, point: SimpleNamespace):
        event["at"] = (point.x, point.y)

    def CGEventPost(self, tap: int, event: dict):
        if "scroll" in event:
            self.world.scrolls.append((event["scroll"], event["at"]))
        elif event["down"]:
            self.world.key(event["code"], event["flags"])


class FakeClipboard:
    """Stand-in for `Clipboard` that holds the last text."""

    def __init__(self):
        self.text = ""

    def put(self, text: str):
        self.text = text


class World:
    """A fake WhatsApp window: chats, composer, attach flow and call menu, driven by keys."""

    def __init__(
        self,
        visible: tuple[str, ...] = ("Anna", "Jarvis Testing", "Family"),
        hidden: tuple[str, ...] = ("Anna Lee", "Zoe"),
        files: tuple[str, ...] = ("/tmp/report.pdf",),
        call_enabled: bool = True,
    ):
        self.visible, self.hidden, self.files = list(visible), list(hidden), set(files)
        self.call_enabled = call_enabled
        self.front = False
        self.raised = False
        self.focus_needs_raise = False
        self.window_open = True
        self.focused: El | None = None
        self.selected = False
        self.covered = False
        self.dead: set[str] = set()
        self.clipboard = FakeClipboard()
        self.current = ""
        self.sent: list[str] = []
        self.sent_files: list[tuple[str, str, str]] = []
        self.log: list[str] = []
        self.scrolls: list[tuple[int, tuple[float, float]]] = []
        self.calls: list[str] = []
        self.mangle: Callable[[str], str] = lambda text: text
        self.attach_kind = ""
        self.goto_sheet: El | None = None
        self.goto = self.ok = self.caption = El()
        self.path = ""
        self.header = El(ident="NavigationBar_HeaderViewButton", desc=MARK)
        self.search = El("AXStaticText", "TokenizedSearchBar_TextView", press=self._focus_search)
        self.results = El()
        self.table = El(ident="ChatListView_TableView")
        self.messages = El(ident="ChatMessagesTableView")
        self.messages.attrs["AXPosition"] = SimpleNamespace(x=100.0, y=50.0)
        self.messages.attrs["AXSize"] = SimpleNamespace(width=400.0, height=600.0)
        self.composer = El("AXTextArea", COMPOSER)
        self.bar = El()
        self.attach = El(ident="ChatBar_AttachMediaButton", press=self._popover)
        self.transient = El()
        self.window = El(
            "AXWindow",
            "SceneWindow",
            children=[
                self.header,
                self.search,
                self.results,
                self.table,
                self.messages,
                self.bar,
                self.attach,
                self.transient,
            ],
        )
        voice = El("AXMenuItem", title=MARK + "Voice Call", enabled=call_enabled)
        voice.press = lambda: self.calls.append("voice")
        video = El("AXMenuItem", title=MARK + "Video Call", enabled=call_enabled)
        video.press = lambda: self.calls.append("video")
        menu = El("AXMenu", children=[voice, video])
        top = El("AXMenuBarItem", title=MARK + "Chat", children=[menu])
        self.app = El("AXApplication", children=[El("AXMenuBar", children=[top])])
        self.app.attrs["AXMenuBar"] = self.app.children[0]
        self.ax = FakeAX(self)
        self.quartz = FakeQuartz(self)
        self.launched = True
        self.apps = self._apps()
        self.refresh()

    def _apps(self) -> SimpleNamespace:
        world = self

        class Running:
            def bundleIdentifier(self) -> str:
                return "net.whatsapp.WhatsApp"

            def processIdentifier(self) -> int:
                return 7

            def activateWithOptions_(self, options: int):
                world.front = True

        class Other:
            def bundleIdentifier(self) -> str:
                return "com.apple.Terminal"

        workspace = SimpleNamespace(
            frontmostApplication=lambda: Other(),
        )
        return SimpleNamespace(
            NSRunningApplication=SimpleNamespace(
                runningApplicationsWithBundleIdentifier_=lambda bundle: (
                    [Running()] if world.launched else []
                ),
                runningApplicationWithProcessIdentifier_=lambda pid: (
                    Running() if pid == 7 else Other()
                ),
            ),
            NSWorkspace=SimpleNamespace(sharedWorkspace=lambda: workspace),
            NSApplicationActivateIgnoringOtherApps=2,
        )

    def refresh(self):
        rows = [El("AXButton", "ChatListView_chipButtonsCell", desc=MARK + "Unread")]
        for name in self.visible:
            if name == self.current:
                rows.append(El("AXStaticText", desc=MARK + name, value="preview of " + name))
            else:
                rows.append(
                    El(
                        "AXButton",
                        desc=MARK + name,
                        value="preview of " + name,
                        press=lambda name=name: self._press_row(name),
                    )
                )
        self.table.children = rows
        self.header.attrs["AXDescription"] = MARK + self.current
        text = self.composer.attrs.get("AXValue")
        self.bar.children = [self.composer] + ([El(ident=SEND, press=self._send)] if text else [])

    def _press_row(self, name: str):
        if not self.covered and name not in self.dead:
            self.open_chat(name)

    def open_chat(self, name: str):
        self.current = name
        self.log.append("open " + name)
        self.refresh()

    def bubble(self, text: str) -> El:
        desc = f"{MARK}Your message, {text}, 13:52, Sent to {self.current}, Sent"
        return El(ident="WAMessageBubbleTableViewCell", desc=desc)

    def _send(self):
        text = self.composer.attrs["AXValue"]
        self.sent.append(text)
        self.log.append("send")
        self.messages.children.append(self.bubble(text))
        self.composer.attrs["AXValue"] = None
        self.refresh()

    def _focus_search(self):
        self.focused = self.search

    def _search(self):
        query = self.search.attrs.get("AXValue") or ""
        names = [
            n for n in self.visible + self.hidden if query and query.casefold() in n.casefold()
        ]
        self.results.children = [
            El(
                "AXButton",
                "ChatListSearchView_ChatResult",
                desc=MARK + n,
                press=lambda n=n: self.open_chat(n),
            )
            for n in names
        ]
        if names:
            hit = El("AXButton", "ChatListSearchView_MessageResult", desc="hit")
            self.results.children.append(hit)

    def _popover(self):
        self.log.append("attach")
        document = El(ident="WAActionSheetController_Document", press=lambda: self._panel("file"))
        photos = El(
            ident="WAActionSheetController_PhotoLibrary", press=lambda: self._panel("photo")
        )
        self.transient.children = [El("AXPopover", children=[document, photos])]

    def _panel(self, kind: str):
        self.attach_kind = kind
        self.log.append(kind)
        self.ok = El(ident="OKButton", enabled=False, press=self._preview)
        cancel = El(ident="CancelButton", press=self._close)
        self.transient.children = [El("AXSheet", "open-panel", children=[self.ok, cancel])]

    def _close(self):
        self.log.append("cancel")
        self.transient.children = []

    def _preview(self):
        self.log.append("ok")
        self.caption = El("AXTextArea", "CaptionBar_TextView")
        chip = El(ident=CHIP, desc=MARK + self.current)
        send = El(ident="WAMultiSendBottomBarView_SendButton", press=self._send_file)
        back = El(ident="MultiSend_BackButton", press=self._close)
        self.transient.children = [El("AXGroup", children=[self.caption, chip, send, back])]

    def _send_file(self):
        self.log.append("preview-send")
        caption = self.caption.attrs.get("AXValue") or ""
        self.sent_files.append((self.path, self.attach_kind, caption))
        self.messages.children.append(self.bubble("file " + self.path))
        self.transient.children = []

    def key(self, code: int, flags: int):
        focused = self.focused
        if code == 9 and flags == CMD and focused is not None:
            text = self.clipboard.text
            if focused is self.composer:
                text = self.mangle(text)
            focused.attrs["AXValue"] = text
            self.selected = False
            self._after(focused)
        elif code == 53 and focused is self.search:
            self.focused = None
            self.covered = False
        elif code == 0 and flags == CMD:
            self.selected = True
        elif code == 51 and self.selected and focused is not None:
            focused.attrs["AXValue"] = None
            self.selected = False
            self._after(focused)
        elif code == 5 and flags == CMD | SHIFT:
            self.log.append("goto")
            self.goto = El("AXTextField", "PathTextField")
            self.goto_sheet = El("AXSheet", "GoToWindow", children=[self.goto])
            self.transient.children.append(self.goto_sheet)
            self.focused = self.goto
        elif code == 36 and self.goto_sheet in self.transient.children:
            self.path = self.goto.attrs.get("AXValue") or ""
            self.transient.children.remove(self.goto_sheet)
            self.ok.attrs["AXEnabled"] = self.path in self.files

    def _after(self, element: El):
        if element is self.search:
            self._search()
        elif element is self.composer:
            self.refresh()
