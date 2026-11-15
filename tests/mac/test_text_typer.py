# ruff: noqa: N802
import asyncio
import threading

import pytest

from jarvis.mac.field_finder import FieldFinder
from jarvis.mac.process_tree import ProcessTree
from jarvis.mac.text_typer import ON_CLIPBOARD, TextTyper
from tests.mac.fake_ax import FakeAx, FakeElement

NO_PARENT = ProcessTree(lambda pid: 0)
TEXT_EDIT = "com.apple.TextEdit"


class FakeClipboard:
    """A clipboard that records the text put on it."""

    def __init__(self):
        self.texts: list[str] = []

    def put(self, text: str):
        """Records `text` as the clipboard's contents."""
        self.texts.append(text)


class Keeper:
    """A stand-in for `FocusKeeper` that names the configured front app."""

    def __init__(self, front: tuple[int, str] | None = (501, TEXT_EDIT)):
        self._front = front

    async def front(self) -> tuple[int, str] | None:
        """Returns the configured front app."""
        return self._front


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


class BlockingFinder(FieldFinder):
    """A finder that holds `find` until the test releases it."""

    def __init__(self, ax: FakeAx):
        super().__init__(ax)
        self.started = threading.Event()
        self.release = threading.Event()

    def find(self, pid: int, bundle_id: str):
        """Returns the focused element after the test releases it."""
        self.started.set()
        self.release.wait(5)
        return super().find(pid, bundle_id)


def make_field(
    ax: FakeAx,
    role: str = "AXTextArea",
    subrole: str = "",
    value: str | None = "Dear Anna,\n",
    settable: bool = True,
    takes_text: bool = True,
    description: str = "",
) -> FakeElement:
    attrs = {ax.kAXRoleAttribute: role, ax.kAXSubroleAttribute: subrole}
    if value is not None:
        attrs[ax.kAXValueAttribute] = value
    if description:
        attrs[ax.kAXDescriptionAttribute] = description
    return FakeElement(
        attrs=attrs,
        settable={ax.kAXSelectedTextAttribute} if settable else set(),
        pid=501,
        takes_text=takes_text,
    )


def focus(ax: FakeAx, field: FakeElement, app_name: str = "TextEdit") -> FakeElement:
    app = FakeElement(
        attrs={ax.kAXTitleAttribute: app_name, ax.kAXFocusedUIElementAttribute: field}, pid=501
    )
    ax.applications[501] = app
    return app


def build(
    ax: FakeAx,
    bundle: str = TEXT_EDIT,
    tree: ProcessTree = NO_PARENT,
) -> tuple[TextTyper, FakeClipboard]:
    clipboard = FakeClipboard()
    return TextTyper(FieldFinder(ax), clipboard, ax, tree, Keeper((501, bundle))), clipboard


async def queued(typer: TextTyper, count: int):
    for _ in range(2000):
        if len(typer._gate._waiters or ()) == count:
            return
        await asyncio.sleep(0)
    raise AssertionError(f"{count} calls never waited at the gate")


def count_inserts(typer: TextTyper) -> list[int]:
    calls = [0]
    original = typer._insert

    def counted(*args):
        calls[0] += 1
        return original(*args)

    typer._insert = counted
    return calls


async def test_a_text_field_takes_the_text():
    ax = FakeAx()
    focus(ax, make_field(ax, role="AXTextField", value=""))
    typer, clipboard = build(ax)

    await typer.put("See you Thursday.", "TextEdit")

    assert clipboard.texts == []
    assert ax.writes[-1][2] == "See you Thursday."


async def test_a_text_area_whose_description_read_fails_takes_the_text():
    ax = FakeAx()
    field = make_field(ax, description="text entry area")
    field.read_errors = {ax.kAXDescriptionAttribute: -25200}
    focus(ax, field)
    typer, clipboard = build(ax)

    await typer.put("See you Thursday.", "TextEdit")

    assert clipboard.texts == []


async def test_a_terminal_bundle_puts_the_text_on_the_clipboard():
    ax = FakeAx()
    focus(ax, make_field(ax), "iTerm2")
    typer, clipboard = build(ax, "com.googlecode.iterm2")

    await typer.put("ls\n", "iTerm2")

    assert (ax.writes, clipboard.texts) == ([], ["ls\n"])


async def test_a_code_editors_terminal_panel_puts_the_text_on_the_clipboard():
    ax = FakeAx()
    focus(ax, make_field(ax, description="Terminal input"), "Code")
    typer, clipboard = build(ax, "com.microsoft.VSCode")

    answer = await typer.put("ls\n", "Code")

    assert answer.startswith("Code is a terminal or runs the assistant")
    assert answer.endswith(ON_CLIPBOARD)
    assert (ax.writes, clipboard.texts) == ([], ["ls\n"])


async def test_an_app_in_the_assistants_process_tree_puts_the_text_on_the_clipboard(monkeypatch):
    monkeypatch.setattr("jarvis.mac.text_typer.os.getpid", lambda: 900)
    tree = ProcessTree(lambda pid: {900: 800, 800: 501, 501: 1}.get(pid, 0))
    ax = FakeAx()
    focus(ax, make_field(ax))
    typer, clipboard = build(ax, tree=tree)

    answer = await typer.put("ls\n", "TextEdit")

    assert answer.startswith("TextEdit is a terminal or runs the assistant")
    assert (ax.writes, clipboard.texts) == ([], ["ls\n"])


async def test_an_unknown_bundle_id_puts_the_text_on_the_clipboard():
    ax = FakeAx()
    focus(ax, make_field(ax), "Mystery")
    typer, clipboard = build(ax, "")

    await typer.put("ls\n", "Mystery")

    assert (ax.writes, clipboard.texts) == ([], ["ls\n"])


async def test_another_app_in_front_puts_the_text_on_the_clipboard():
    ax = FakeAx()
    focus(ax, make_field(ax))
    typer, clipboard = build(ax)

    await typer.put("See you Thursday.", "Mail")

    assert (ax.writes, clipboard.texts) == ([], ["See you Thursday."])


async def test_a_password_field_puts_the_text_on_the_clipboard():
    ax = FakeAx()
    focus(ax, make_field(ax, role="AXSecureTextField"))
    typer, clipboard = build(ax)

    await typer.put("hunter2", "TextEdit")

    assert (ax.writes, clipboard.texts) == ([], ["hunter2"])


async def test_a_newline_into_a_one_line_field_puts_the_text_on_the_clipboard():
    ax = FakeAx()
    focus(ax, make_field(ax, role="AXTextField", value="Subject"))
    typer, clipboard = build(ax)

    await typer.put("line one\nline two", "TextEdit")

    assert ax.writes == []


async def test_an_unreadable_role_puts_the_text_on_the_clipboard():
    ax = FakeAx()
    field = make_field(ax)
    field.read_errors = {ax.kAXRoleAttribute: -25204}
    focus(ax, field)
    typer, clipboard = build(ax)

    await typer.put("See you Thursday.", "TextEdit")

    assert (ax.writes, clipboard.texts) == ([], ["See you Thursday."])


async def test_a_write_left_unconfirmed_puts_the_text_on_the_clipboard():
    ax = FakeAx()
    focus(ax, make_field(ax, takes_text=False))
    typer, clipboard = build(ax)

    await typer.put("See you Thursday.", "TextEdit")

    assert clipboard.texts == ["See you Thursday."]


async def test_no_front_app_puts_the_text_on_the_clipboard():
    ax = FakeAx()
    clipboard = FakeClipboard()
    typer = TextTyper(FieldFinder(ax), clipboard, ax, NO_PARENT, Keeper(None))

    await typer.put("See you Thursday.", "TextEdit")

    assert clipboard.texts == ["See you Thursday."]


async def test_two_puts_run_one_after_the_other():
    ax = BlockingWriteAx()
    focus(ax, make_field(ax))
    typer, clipboard = build(ax)
    inserts = count_inserts(typer)

    first = asyncio.create_task(typer.put("See you Thursday.", "TextEdit"))
    assert await asyncio.to_thread(ax.entered.wait, 5)
    second = asyncio.create_task(typer.put("Best, Denis", "TextEdit"))
    await queued(typer, 1)
    assert inserts[0] == 1
    ax.release.set()

    await first
    await second
    assert len(ax.writes) == 2
    assert clipboard.texts == []


async def test_a_put_cancelled_before_the_write_writes_nothing():
    ax = FakeAx()
    focus(ax, make_field(ax))
    finder = BlockingFinder(ax)
    clipboard = FakeClipboard()
    typer = TextTyper(finder, clipboard, ax, NO_PARENT, Keeper())
    answered = threading.Event()
    original = typer._answer

    def spy(target, line, fallback):
        result = original(target, line, fallback)
        answered.set()
        return result

    typer._answer = spy
    task = asyncio.create_task(typer.put("See you Thursday.", "TextEdit"))

    assert await asyncio.to_thread(finder.started.wait, 5)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    finder.release.set()

    assert await asyncio.to_thread(answered.wait, 5)
    assert ax.writes == []
    assert clipboard.texts == []
