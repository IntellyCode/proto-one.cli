# ruff: noqa: N802
import asyncio
import threading

import pytest

from jarvis.mac.osa_error import OsaError
from jarvis.mac.text_typer import AX_ACCESS, PASTE, PASTE_TIMEOUT_S, TextTyper
from tests.mac.fake_ax import FakeAx, FakeElement

TEXT_EDIT = "com.apple.TextEdit"
FRONT = (501, TEXT_EDIT)


class FakeClipboard:
    """A clipboard that records the text put on it."""

    def __init__(self):
        self.texts: list[str] = []

    def put(self, text: str):
        """Records `text` as the clipboard's contents."""
        self.texts.append(text)


class FakeApplication:
    """A running app answering with its display name."""

    def __init__(self, name: str):
        self._name = name

    def localizedName(self) -> str:
        """Returns the app's display name."""
        return self._name


class FakeApps:
    """The AppKit stand-in, naming the running app of each pid."""

    def __init__(self, names: dict[int, str]):
        self.NSRunningApplication = self
        self._names = names

    def runningApplicationWithProcessIdentifier_(self, pid: int) -> FakeApplication:
        """Returns the running app of `pid`."""
        return FakeApplication(self._names[pid])


class Keeper:
    """A stand-in for `FocusKeeper` answering each call with the next front."""

    def __init__(self, *fronts: tuple[int, str] | None):
        self._fronts = list(fronts)

    async def front(self) -> tuple[int, str] | None:
        """Returns the next front, and the last one for every later call."""
        return self._fronts.pop(0) if len(self._fronts) > 1 else self._fronts[0]


class FakeRunner:
    """An `OsaRunner` stand-in that records its scripts and can raise."""

    def __init__(self, error: Exception | None = None):
        self.calls: list[tuple[str, tuple[str, ...], float | None]] = []
        self._error = error

    async def jxa(self, script: str, *args: str, timeout_s: float | None = None) -> str:
        """Records the script and returns "ok", or raises the configured error."""
        self.calls.append((script, args, timeout_s))
        if self._error is not None:
            raise self._error
        return "ok"


class BlockingWriteAx(FakeAx):
    """A fake accessibility module whose write waits until the test releases it."""

    def __init__(self):
        super().__init__()
        self.entered = threading.Event()
        self.release = threading.Event()

    def AXUIElementSetAttributeValue(self, element, name, value):
        """Signals the write, waits for the release, then writes."""
        self.entered.set()
        self.release.wait(5)
        return super().AXUIElementSetAttributeValue(element, name, value)


class ReformattingAx(FakeAx):
    """A fake accessibility module whose field stores typed text with its newlines as spaces."""

    def AXUIElementSetAttributeValue(self, element, name, value):
        """Stores the text with each newline replaced by a space."""
        return super().AXUIElementSetAttributeValue(element, name, value.replace("\n", " "))


def field(
    ax: FakeAx,
    value: str | None = "Dear Anna,\n",
    takes_text: bool = True,
    write_error: int = 0,
) -> FakeElement:
    attrs = {} if value is None else {ax.kAXValueAttribute: value}
    return FakeElement(attrs=attrs, pid=501, takes_text=takes_text, write_error=write_error)


def focus(ax: FakeAx, element: FakeElement, pid: int = 501) -> FakeElement:
    app = FakeElement(attrs={ax.kAXFocusedUIElementAttribute: element}, pid=pid)
    ax.applications[pid] = app
    return app


def build(
    ax: FakeAx,
    runner: FakeRunner | None = None,
    fronts: tuple[tuple[int, str] | None, ...] = (FRONT,),
    names: dict[int, str] | None = None,
) -> tuple[TextTyper, FakeClipboard, FakeRunner]:
    clipboard = FakeClipboard()
    typing_runner = runner or FakeRunner()
    apps = FakeApps(names or {501: "TextEdit"})
    typer = TextTyper(ax, apps, clipboard, Keeper(*fronts), typing_runner)
    return typer, clipboard, typing_runner


async def queued(typer: TextTyper, count: int):
    for _ in range(2000):
        if len(typer._gate._waiters or ()) == count:
            return
        await asyncio.sleep(0)
    raise AssertionError(f"{count} calls never waited at the gate")


async def unlocked(typer: TextTyper):
    for _ in range(500):
        if not typer._gate.locked():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("the gate stayed locked")


async def test_a_confirmed_write_types_the_text():
    ax = FakeAx()
    focus(ax, field(ax))
    typer, clipboard, runner = build(ax)

    answer = await typer.put("See you Thursday.", "TextEdit")

    assert answer == "Typed 17 characters into TextEdit."
    assert (clipboard.texts, runner.calls) == ([], [])


async def test_a_field_that_stores_the_text_reformatted_types_it():
    ax = ReformattingAx()
    focus(ax, field(ax, value=""))
    typer, clipboard, runner = build(ax)

    answer = await typer.put("Dear Anna,\nSee you Thursday.", "TextEdit")

    assert answer == "Typed 28 characters into TextEdit."
    assert (clipboard.texts, runner.calls) == ([], [])


async def test_a_set_error_pastes_the_text():
    ax = FakeAx()
    focus(ax, field(ax, write_error=-25204))
    typer, clipboard, runner = build(ax)

    answer = await typer.put("See you Thursday.", "TextEdit")

    assert clipboard.texts == ["See you Thursday."]
    assert runner.calls == [(PASTE, (), PASTE_TIMEOUT_S)]
    assert answer == "Pasted 17 characters into TextEdit."


async def test_an_unreadable_value_pastes_the_text_without_a_set():
    ax = FakeAx()
    focus(ax, field(ax, value=None))
    typer, clipboard, runner = build(ax)

    answer = await typer.put("See you Thursday.", "TextEdit")

    assert ax.writes == []
    assert clipboard.texts == ["See you Thursday."]
    assert answer == "Pasted 17 characters into TextEdit."


async def test_a_success_with_an_unchanged_value_pastes_the_text():
    ax = FakeAx()
    focus(ax, field(ax, takes_text=False))
    typer, clipboard, runner = build(ax)

    answer = await typer.put("See you Thursday.", "TextEdit")

    assert len(ax.writes) == 1
    assert clipboard.texts == ["See you Thursday."]
    assert answer == "Pasted 17 characters into TextEdit."


async def test_another_front_app_takes_nothing():
    ax = FakeAx()
    focus(ax, field(ax))
    typer, clipboard, runner = build(ax)

    answer = await typer.put("See you Thursday.", "Mail")

    assert answer == (
        "The front app is now TextEdit, and the text was meant for Mail; nothing went in."
    )
    assert (ax.writes, clipboard.texts, runner.calls) == ([], [], [])


async def test_a_front_change_before_the_paste_sends_no_keystroke():
    ax = FakeAx()
    focus(ax, field(ax, takes_text=False))
    typer, clipboard, runner = build(
        ax,
        fronts=(FRONT, (700, "com.apple.mail")),
        names={501: "TextEdit", 700: "Mail"},
    )

    answer = await typer.put("See you Thursday.", "TextEdit")

    assert clipboard.texts == ["See you Thursday."]
    assert runner.calls == []
    assert answer == "The front app changed to Mail before the paste; nothing went in."


async def test_a_failed_keystroke_answers_the_failure():
    ax = FakeAx()
    focus(ax, field(ax, takes_text=False))
    runner = FakeRunner(OsaError("Not authorized to send Apple events."))
    typer, clipboard, _ = build(ax, runner=runner)

    answer = await typer.put("See you Thursday.", "TextEdit")

    assert clipboard.texts == ["See you Thursday."]
    assert answer == (
        "The Command-V into TextEdit failed (Not authorized to send Apple events.)."
    )


async def test_an_untrusted_process_answers_the_access_line():
    ax = FakeAx(trusted=False)
    typer, clipboard, runner = build(ax)

    answer = await typer.put("See you Thursday.", "TextEdit")

    assert answer == AX_ACCESS
    assert (clipboard.texts, runner.calls) == ([], [])


async def test_a_second_put_waits_for_the_first():
    ax = BlockingWriteAx()
    focus(ax, field(ax))
    typer, clipboard, _ = build(ax)

    first = asyncio.create_task(typer.put("See you Thursday.", "TextEdit"))
    assert await asyncio.to_thread(ax.entered.wait, 5)
    second = asyncio.create_task(typer.put("Best, Denis", "TextEdit"))
    await queued(typer, 1)
    assert ax.writes == []
    ax.release.set()

    assert await first == "Typed 17 characters into TextEdit."
    assert await second == "Typed 11 characters into TextEdit."
    assert len(ax.writes) == 2
    assert clipboard.texts == []


async def test_a_put_cancelled_during_its_write_pastes_nothing():
    ax = BlockingWriteAx()
    focus(ax, field(ax, takes_text=False))
    typer, clipboard, runner = build(ax)

    task = asyncio.create_task(typer.put("See you Thursday.", "TextEdit"))
    assert await asyncio.to_thread(ax.entered.wait, 5)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    ax.release.set()
    await unlocked(typer)

    assert (clipboard.texts, runner.calls) == ([], [])
