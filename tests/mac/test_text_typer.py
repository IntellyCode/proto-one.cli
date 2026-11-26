# ruff: noqa: N802, N815
import asyncio

import pytest
from loguru import logger

from jarvis.hotkeys.key_tap import OWN_EVENT
from jarvis.mac import text_typer
from jarvis.mac.text_insert import TextInsert
from jarvis.mac.text_typer import AX_ACCESS, TextTyper, typing_chunks

APPS = {
    501: ("TextEdit", "com.apple.TextEdit"),
    700: ("Mail", "com.apple.mail"),
    800: ("Google Chrome", "com.google.Chrome"),
    900: ("Finder", "com.apple.finder"),
}


class FakeAx:
    """The ApplicationServices stand-in: the grant, the focused element, its role and selection.

    `selection` is the focused element's selected range, None where it reports none;
    `settable` says whether its selected text takes a set, and `refuse` names the attributes
    whose set fails. `text` holds the selected text each set puts in.
    """

    kAXValueCFRangeType = 4

    def __init__(
        self,
        trusted: bool = True,
        role: str | None = "AXTextArea",
        error: int = 0,
        selection: tuple[int, int] | None = (0, 0),
        settable: bool = True,
    ):
        self._trusted = trusted
        self._role = role
        self._error = error
        self.focused = "focused"
        self.selection = selection
        self.settable = settable
        self.refuse: set[str] = set()
        self.text: list[str] = []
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

    def AXUIElementIsAttributeSettable(self, element, attribute: str, out) -> tuple[int, bool]:
        """Returns whether the selected text takes a set."""
        return 0, self.settable

    def AXUIElementSetAttributeValue(self, element, attribute: str, value) -> int:
        """Sets the selection, or puts text in place of it; a refused attribute fails."""
        if attribute in self.refuse:
            return -25200
        if attribute == "AXSelectedTextRange":
            self.selection = value
        else:
            self.text.append(value)
            self.selection = (self.selection[0] + len(value), 0)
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
    kCGEventSourceUserData = 42

    def __init__(self, *pids: int):
        self._pids = list(pids)
        self.posted: list[tuple] = []

    def CGEventCreateKeyboardEvent(self, source, key: int, down: bool) -> dict:
        """Returns a recorded keyboard event."""
        return {"key": key, "down": down, "flags": None, "text": None, "mark": None}

    def CGEventSetIntegerValueField(self, event: dict, field: int, value: int):
        """Sets the event's source user data."""
        assert field == self.kCGEventSourceUserData
        event["mark"] = value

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
            ("tap", 1, {"key": 9, "down": True, "flags": flags, "text": None, "mark": OWN_EVENT}),
            ("tap", 1, {"key": 9, "down": False, "flags": flags, "text": None, "mark": OWN_EVENT}),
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


async def transcribe(typer: TextTyper, text: str) -> TextInsert | None:
    field = await typer.focus()
    return None if field is None else await typer.insert(field, text)


async def test_a_transcription_goes_into_a_text_field_and_leaves_the_text():
    typer, clipboard, quartz = build()

    insert = await transcribe(typer, "Hello there. ")

    assert insert is not None and (insert.start, insert.text) == (0, "Hello there. ")
    assert insert.field.element == "focused"
    assert clipboard.texts == ["Hello there. "]
    assert quartz.command_v()


async def test_a_web_area_a_group_no_focus_and_a_timeout_all_put_the_piece_in():
    for ax in (FakeAx(role="AXWebArea"), FakeAx(role="AXGroup"), FakeAx(role=None),
               FakeAx(error=-25204)):
        typer, _, quartz = build(ax=ax)

        assert await transcribe(typer, "Hello there. ") is not None
        assert quartz.command_v()


async def test_a_clear_non_text_focus_holds_the_piece_back():
    for pid, role in ((501, "AXButton"), (501, "AXOutline"), (501, "AXWindow"),
                      (900, "AXScrollArea")):
        typer, clipboard, quartz = build(pid, role=role)

        assert await typer.focus() is None
        assert (clipboard.texts, quartz.posted) == ([], [])


async def test_the_focus_query_carries_the_accessibility_timeout():
    ax = FakeAx()
    typer, _, _ = build(ax=ax)

    await typer.focus()
    assert ax.timeouts == [0.5, 0.5]


async def test_the_same_field_read_twice_is_equal():
    typer, _, _ = build()

    assert await typer.focus() == await typer.focus()


async def test_a_missing_grant_takes_nothing_and_warns_once():
    lines: list[str] = []
    sink = logger.add(lambda message: lines.append(message.record["message"]), level="WARNING")
    typer, clipboard, _ = build(trusted=False)

    assert await typer.focus() is None
    assert await typer.focus() is None
    logger.remove(sink)
    assert len(lines) == 1
    assert clipboard.texts == []


async def test_a_selection_collapses_to_its_end_before_the_paste():
    ax = FakeAx(selection=(4, 6))
    typer, _, quartz = build(ax=ax)

    insert = await transcribe(typer, "after it ")

    assert ax.selection == (10, 0)
    assert insert is not None and insert.start == 10
    assert quartz.command_v()


async def test_a_selection_that_stays_takes_nothing():
    ax = FakeAx(selection=(4, 6))
    ax.refuse.add("AXSelectedTextRange")
    typer, clipboard, quartz = build(ax=ax)

    assert await transcribe(typer, "after it ") is None
    assert (clipboard.texts, quartz.posted) == ([], [])


async def test_a_replace_sets_the_selected_text_where_the_field_takes_it():
    ax = FakeAx(selection=(3, 0))
    typer, clipboard, quartz = build(ax=ax)
    last = await transcribe(typer, "One. ")
    ax.selection = (8, 0)
    quartz.posted.clear()

    joined = await typer.replace(last, "One and two. ")

    assert joined is not None and (joined.start, joined.text) == (3, "One and two. ")
    assert ax.text == ["One and two. "]
    assert quartz.posted == []
    assert clipboard.texts == ["One. "]


async def test_a_replace_puts_nothing_in_where_the_selected_text_is_unsettable():
    ax = FakeAx(selection=(0, 0), settable=False)
    typer, clipboard, quartz = build(ax=ax)
    last = await transcribe(typer, "One. ")
    ax.selection = (5, 0)
    quartz.posted.clear()

    assert await typer.replace(last, "One and two. ") is None
    assert (ax.text, quartz.posted, clipboard.texts) == ([], [], ["One. "])


async def test_a_field_reports_whether_its_selected_text_is_settable():
    for settable in (True, False):
        typer, _, _ = build(ax=FakeAx(settable=settable))

        field = await typer.focus()
        assert field is not None and field.replaces is settable


async def test_a_failed_text_set_returns_the_caret_and_puts_nothing_in():
    ax = FakeAx(selection=(0, 0))
    typer, _, quartz = build(ax=ax)
    last = await transcribe(typer, "One. ")
    ax.selection = (5, 0)
    ax.refuse.add("AXSelectedText")
    quartz.posted.clear()

    assert await typer.replace(last, "One and two. ") is None
    assert (ax.text, quartz.posted, ax.selection) == ([], [], (5, 0))


async def test_a_moved_caret_or_another_field_leaves_the_last_piece():
    for move in ("caret", "selection", "field"):
        ax = FakeAx(selection=(0, 0))
        typer, clipboard, quartz = build(ax=ax)
        last = await transcribe(typer, "One. ")
        ax.selection = {"caret": (7, 0), "selection": (2, 3), "field": (5, 0)}[move]
        if move == "field":
            ax.focused = "subject"
        quartz.posted.clear()

        assert await typer.replace(last, "One and two. ") is None
        assert (ax.text, quartz.posted, clipboard.texts) == ([], [], ["One. "])
