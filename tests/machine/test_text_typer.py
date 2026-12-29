# ruff: noqa: N802, N815
import asyncio

import pytest

from jarvis.machine.macos import text_typer
from jarvis.machine.macos.text_typer import AX_ACCESS, TextTyper, typing_chunks

APPS = {
    501: ("TextEdit", "com.apple.TextEdit"),
    700: ("Mail", "com.apple.mail"),
    800: ("Google Chrome", "com.google.Chrome"),
    900: ("Finder", "com.apple.finder"),
}


class FakeAx:
    """The ApplicationServices stand-in: the grant, the focused element, its role and selection.

    `selection` is the focused element's selected range, None where it reports none;
    `refuse` names the attributes whose set fails.
    """

    kAXValueCFRangeType = 4

    def __init__(
        self,
        trusted: bool = True,
        role: str | None = "AXTextArea",
        error: int = 0,
        selection: tuple[int, int] | None = (0, 0),
    ):
        self._trusted = trusted
        self._role = role
        self._error = error
        self.focused = "focused"
        self.selection = selection
        self.refuse: set[str] = set()
        self.timeouts: list[float] = []

    def AXIsProcessTrusted(self) -> bool:
        """Returns the grant."""
        return self._trusted

    def AXUIElementCreateApplication(self, pid: int) -> str:
        """Returns the app element of `pid`."""
        return f"app {pid}"

    def AXUIElementSetMessagingTimeout(self, element, seconds: float) -> int:
        """Records the timeout."""
        self.timeouts.append(seconds)
        return 0

    def AXUIElementCopyAttributeValue(self, element, attribute: str, out):
        """Returns the focused element, or its role, or the configured error."""
        if self._error:
            return self._error, None
        if attribute == "AXFocusedUIElement":
            return (0, self.focused) if self._role is not None else (-25212, None)
        if attribute == "AXSelectedTextRange":
            return (0, self.selection) if self.selection is not None else (-25212, None)
        return 0, self._role

    def AXValueGetValue(self, value, kind: int, out) -> tuple[bool, tuple[int, int]]:
        """Returns the range a value holds."""
        return True, value

    def AXValueCreate(self, kind: int, value: tuple[int, int]) -> tuple[int, int]:
        """Returns the range as its own value."""
        return value

    def CFRange(self, location: int, length: int) -> tuple[int, int]:
        """Returns the range as a pair."""
        return location, length

    def AXUIElementSetAttributeValue(self, element, attribute: str, value) -> int:
        """Sets the selection; a refused attribute fails."""
        if attribute in self.refuse:
            return -25200
        self.selection = value
        return 0


class FakeApplication:
    """A running app with its pid, display name and bundle id."""

    def __init__(self, pid: int):
        self._pid = pid

    def processIdentifier(self) -> int:
        """Returns the pid."""
        return self._pid

    def localizedName(self) -> str:
        """Returns the display name."""
        return APPS[self._pid][0]

    def bundleIdentifier(self) -> str:
        """Returns the bundle id."""
        return APPS[self._pid][1]


class FakeApps:
    """The AppKit stand-in, giving the running app of each pid."""

    def __init__(self):
        self.NSRunningApplication = self

    def runningApplicationWithProcessIdentifier_(self, pid: int) -> FakeApplication:
        """Returns the running app of `pid`."""
        return FakeApplication(pid)


class FakeQuartz:
    """The Quartz stand-in whose window list puts each next pid's window in front."""

    kCGWindowListOptionOnScreenOnly = 1
    kCGWindowListExcludeDesktopElements = 16
    kCGNullWindowID = 0
    kCGWindowLayer = "kCGWindowLayer"
    kCGWindowOwnerPID = "kCGWindowOwnerPID"

    kCGEventFlagMaskCommand = 1 << 20
    kCGSessionEventTap = 1

    def __init__(self, *pids: int):
        self._pids = list(pids)
        self.posted: list[tuple] = []

    def CGEventCreateKeyboardEvent(self, source, key: int, down: bool) -> dict:
        """Returns a recorded keyboard event."""
        return {"key": key, "down": down, "flags": None, "text": None}

    def CGEventSetFlags(self, event: dict, flags: int):
        """Sets the event's flags."""
        event["flags"] = flags

    def CGEventKeyboardSetUnicodeString(self, event: dict, length: int, text: str):
        """Sets the event's text."""
        event["text"] = (length, text)

    def CGEventPost(self, tap: int, event: dict):
        """Records a post to the session tap."""
        self.posted.append(("tap", tap, event))

    def CGEventPostToPid(self, pid: int, event: dict):
        """Records a post to a process."""
        self.posted.append(("pid", pid, event))

    def command_v(self) -> bool:
        """Returns whether the posts are exactly Command-V down and up."""
        flags = self.kCGEventFlagMaskCommand
        return self.posted == [
            ("tap", 1, {"key": 9, "down": True, "flags": flags, "text": None}),
            ("tap", 1, {"key": 9, "down": False, "flags": flags, "text": None}),
        ]

    def CGWindowListCopyWindowInfo(self, options: int, window: int) -> list[dict]:
        """Returns a floating panel above the next front pid's window."""
        pid = self._pids.pop(0) if len(self._pids) > 1 else self._pids[0]
        return [
            {self.kCGWindowLayer: 3, self.kCGWindowOwnerPID: 999},
            {self.kCGWindowLayer: 0, self.kCGWindowOwnerPID: pid},
        ]


class FakeClipboard:
    """A clipboard that records the text put on it."""

    def __init__(self):
        self.texts: list[str] = []

    def put(self, text: str):
        """Records `text` as the clipboard's contents."""
        self.texts.append(text)


def build(
    *pids: int, trusted: bool = True, role: str | None = "AXTextArea", ax: FakeAx | None = None
) -> tuple[TextTyper, FakeClipboard, FakeQuartz]:
    board = FakeClipboard()
    quartz = FakeQuartz(*(pids or (501,)))
    typer = TextTyper(ax or FakeAx(trusted, role), FakeApps(), quartz, board)
    return typer, board, quartz


async def test_a_put_pastes_the_text_with_native_command_v():
    typer, clipboard, quartz = build()

    answer = await typer.put("See you Thursday.", "TextEdit")

    assert clipboard.texts == ["See you Thursday."]
    assert quartz.command_v()
    assert answer == "Pasted 17 characters into TextEdit."


async def test_a_front_put_pastes_into_the_app_in_front():
    typer, clipboard, _ = build()

    answer = await typer.put_front("See you Thursday.")

    assert clipboard.texts == ["See you Thursday."]
    assert answer == "Pasted 17 characters into TextEdit."


async def test_another_front_app_takes_nothing():
    typer, clipboard, quartz = build()

    answer = await typer.put("See you Thursday.", "Mail")

    assert answer == (
        "The front app is now TextEdit, and the text was meant for Mail; nothing went in."
    )
    assert (clipboard.texts, quartz.posted) == ([], [])


async def test_a_front_change_before_the_paste_sends_no_keystroke():
    typer, _, quartz = build(501, 700)

    answer = await typer.put("See you Thursday.", "TextEdit")

    assert quartz.posted == []
    assert answer == "The front app changed to Mail before the paste; nothing went in."


async def test_an_untrusted_process_answers_the_access_line():
    typer, clipboard, quartz = build(trusted=False)

    answer = await typer.put("See you Thursday.", "TextEdit")

    assert answer == AX_ACCESS
    assert (clipboard.texts, quartz.posted) == ([], [])


async def test_a_put_cancelled_at_the_gate_pastes_nothing():
    typer, clipboard, quartz = build()
    await typer._gate.acquire()

    task = asyncio.create_task(typer.put("See you Thursday.", "TextEdit"))
    await asyncio.sleep(0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    typer._gate.release()
    await asyncio.sleep(0)

    assert (clipboard.texts, quartz.posted) == ([], [])


async def test_a_chromium_browser_gets_the_text_typed_to_its_process(monkeypatch):
    monkeypatch.setattr(text_typer, "CHUNK_PAUSE_S", 0)
    typer, clipboard, quartz = build(800)
    text = "Typed into Chrome without a paste."

    answer = await typer.put(text, "Google Chrome")

    assert answer == f"Typed {len(text)} characters into Google Chrome."
    assert {kind for kind, _, _ in quartz.posted} == {"pid"}
    assert {target for _, target, _ in quartz.posted} == {800}
    downs = [event["text"][1] for _, _, event in quartz.posted if event["down"]]
    assert "".join(downs) == text
    assert clipboard.texts == [text]


async def test_a_chromium_text_with_a_line_break_goes_in_by_command_v():
    typer, _, quartz = build(800)

    await typer.put("Two\nlines.", "Google Chrome")

    assert quartz.command_v()


def test_typing_chunks_hold_whole_characters_and_fold_a_lone_tail():
    chunks = typing_chunks("a" * 20 + "b")
    assert chunks == ["a" * 19, "ab"]
    assert typing_chunks("😀" * 11) == ["😀" * 9, "😀" * 2]
    assert typing_chunks("x") is None
    assert typing_chunks("tab\there") is None
    assert typing_chunks("y" * 2001) is None


async def test_a_paste_puts_the_text_on_the_clipboard_and_presses_command_v_once():
    typer, clipboard, quartz = build(900)

    await typer.paste("Two sentences. One paste.")

    assert clipboard.texts == ["Two sentences. One paste."]
    assert quartz.command_v()
