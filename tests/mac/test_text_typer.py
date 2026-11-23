# ruff: noqa: N802, N815
import asyncio

import pytest

from jarvis.mac.osa_error import OsaError
from jarvis.mac.text_typer import AX_ACCESS, PASTE, PASTE_TIMEOUT_S, TextTyper

APPS = {501: ("TextEdit", "com.apple.TextEdit"), 700: ("Mail", "com.apple.mail")}


class FakeAx:
    """The ApplicationServices stand-in answering whether the Accessibility grant is in place."""

    def __init__(self, trusted: bool = True):
        self._trusted = trusted

    def AXIsProcessTrusted(self) -> bool:
        """Returns the grant."""
        return self._trusted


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

    def __init__(self, *pids: int):
        self._pids = list(pids)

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


def build(
    *pids: int, trusted: bool = True, runner: FakeRunner | None = None
) -> tuple[TextTyper, FakeClipboard, FakeRunner]:
    board = FakeClipboard()
    typing_runner = runner or FakeRunner()
    quartz = FakeQuartz(*(pids or (501,)))
    typer = TextTyper(FakeAx(trusted), FakeApps(), quartz, board, typing_runner)
    return typer, board, typing_runner


async def test_a_put_pastes_the_text_into_the_front_app():
    typer, clipboard, runner = build()

    answer = await typer.put("See you Thursday.", "TextEdit")

    assert clipboard.texts == ["See you Thursday."]
    assert runner.calls == [(PASTE, (), PASTE_TIMEOUT_S)]
    assert answer == "Pasted 17 characters into TextEdit."


async def test_a_front_put_pastes_into_the_app_in_front():
    typer, clipboard, runner = build()

    answer = await typer.put_front("See you Thursday.")

    assert clipboard.texts == ["See you Thursday."]
    assert answer == "Pasted 17 characters into TextEdit."


async def test_another_front_app_takes_nothing():
    typer, clipboard, runner = build()

    answer = await typer.put("See you Thursday.", "Mail")

    assert answer == (
        "The front app is now TextEdit, and the text was meant for Mail; nothing went in."
    )
    assert (clipboard.texts, runner.calls) == ([], [])


async def test_a_front_change_before_the_paste_sends_no_keystroke():
    typer, clipboard, runner = build(501, 700)

    answer = await typer.put("See you Thursday.", "TextEdit")

    assert runner.calls == []
    assert answer == "The front app changed to Mail before the paste; nothing went in."


async def test_a_failed_keystroke_answers_the_failure():
    typer, _, _ = build(runner=FakeRunner(OsaError("Not authorized to send Apple events.")))

    answer = await typer.put("See you Thursday.", "TextEdit")

    assert answer == (
        "The Command-V into TextEdit failed (Not authorized to send Apple events.)."
    )


async def test_an_untrusted_process_answers_the_access_line():
    typer, clipboard, runner = build(trusted=False)

    answer = await typer.put("See you Thursday.", "TextEdit")

    assert answer == AX_ACCESS
    assert (clipboard.texts, runner.calls) == ([], [])


async def test_a_put_cancelled_at_the_gate_pastes_nothing():
    typer, clipboard, runner = build()
    await typer._gate.acquire()

    task = asyncio.create_task(typer.put("See you Thursday.", "TextEdit"))
    await asyncio.sleep(0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    typer._gate.release()
    await asyncio.sleep(0)

    assert (clipboard.texts, runner.calls) == ([], [])
