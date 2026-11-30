import pytest

from jarvis.mac.terminal_app import ENTER, OPEN, RAISE, TEXT, WINDOWS, TerminalApp


class FakeRunner:
    """Stand-in for `OsaRunner` that records AppleScript calls and answers a scripted value."""

    def __init__(self, answer: str):
        self._answer = answer
        self.calls: list[tuple[str, tuple[str, ...]]] = []

    async def applescript(self, script: str, *args: str) -> str:
        """Records the script and argv and returns the answer."""
        self.calls.append((script, args))
        return self._answer


async def test_open_passes_folder_and_command_as_argv_and_returns_the_window_id():
    runner = FakeRunner("412")
    assert await TerminalApp(runner).open("/Users/a/it's here", "claude") == 412
    assert runner.calls == [(OPEN, ("/Users/a/it's here", "claude"))]


async def test_enter_targets_the_window_by_id():
    runner = FakeRunner("ok")
    await TerminalApp(runner).enter(412, "yes")
    assert runner.calls == [(ENTER, ("412", "yes"))]


async def test_windows_returns_one_line_per_window():
    runner = FakeRunner("412\tclaude\ttrue\n413\tzsh\tfalse")
    assert await TerminalApp(runner).windows() == ["412\tclaude\ttrue", "413\tzsh\tfalse"]
    assert runner.calls == [(WINDOWS, ())]


async def test_raise_last_targets_the_window_last_opened_or_entered():
    runner = FakeRunner("412")
    app = TerminalApp(runner)
    with pytest.raises(ValueError, match="nothing in Terminal"):
        await app.raise_last()
    await app.open("/tmp", "")
    await app.enter(413, "yes")
    await app.raise_last()
    assert runner.calls[-1] == (RAISE, ("413",))


async def test_text_reads_the_scrollback_of_the_window_by_id():
    runner = FakeRunner("$ ls\nfile")
    assert await TerminalApp(runner).text(412) == "$ ls\nfile"
    assert runner.calls == [(TEXT, ("412",))]


def test_the_open_script_leaves_terminal_behind_and_reads_the_new_tabs_window():
    assert "activate" not in OPEN
    assert "set newTab to do script shellLine" in OPEN
    assert "if selected tab of w is newTab" in OPEN
