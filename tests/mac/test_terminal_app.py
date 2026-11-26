from jarvis.mac.terminal_app import ENTER, OPEN, WINDOWS, TerminalApp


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
