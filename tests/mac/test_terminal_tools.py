from pathlib import Path

from jarvis.mac.terminal_tools import TerminalTools


class FakeApp:
    """Stand-in for `TerminalApp` that records its calls."""

    def __init__(self, lines: list[str] | None = None):
        self._lines = lines or []
        self.opened: list[tuple[str, str]] = []
        self.entered: list[tuple[int, str]] = []

    async def open(self, folder: str, command: str) -> int:
        """Records the open and returns window 412."""
        self.opened.append((folder, command))
        return 412

    async def enter(self, window: int, text: str):
        """Records the line."""
        self.entered.append((window, text))

    async def windows(self) -> list[str]:
        """Returns the scripted lines."""
        return self._lines


async def call(app: FakeApp, name: str, args: dict) -> str:
    """Runs the tool named `name` and returns its text."""
    definition = next(item for item in TerminalTools(app).tools() if item.name == name)
    return (await definition.handler(args))["content"][0]["text"]


async def test_run_opens_a_window_in_the_folder_with_the_command(tmp_path: Path):
    app = FakeApp()
    reply = await call(app, "terminal_run", {"folder": str(tmp_path), "command": "claude"})
    assert app.opened == [(str(tmp_path), "claude")]
    assert reply == f"Terminal window 412 is open in {tmp_path} and ran `claude`."


async def test_run_answers_a_missing_folder_as_text(tmp_path: Path):
    app = FakeApp()
    reply = await call(app, "terminal_run", {"folder": str(tmp_path / "none")})
    assert reply.endswith("is no folder.") and app.opened == []


async def test_run_answers_a_relative_folder_as_text():
    reply = await call(FakeApp(), "terminal_run", {"folder": "repo"})
    assert "relative" in reply


async def test_type_enters_the_line_in_the_window():
    app = FakeApp()
    await call(app, "terminal_type", {"window": 412, "text": "yes"})
    assert app.entered == [(412, "yes")]


async def test_windows_lists_or_says_none():
    assert await call(FakeApp(["412\tzsh\tfalse"]), "terminal_windows", {}) == "412\tzsh\tfalse"
    assert await call(FakeApp(), "terminal_windows", {}) == "Terminal has no window open."
