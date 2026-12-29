from pathlib import Path

from jarvis.mac.terminal.terminal_tools import TerminalTools
from tests.fakes.served import served


class FakeApp:
    """Stand-in for `TerminalApp` that records its calls."""

    def __init__(self, lines: list[str] | None = None, screen: str = ""):
        self._lines = lines or []
        self._screen = screen
        self.opened: list[tuple[str, str]] = []
        self.entered: list[tuple[int, str]] = []

    async def open(self, folder: str, command: str) -> int:
        """Records the open and returns window 412."""
        self.opened.append((folder, command))
        return 412

    async def enter(self, window: int, text: str):
        """Records the line."""
        self.entered.append((window, text))

    async def text(self, window: int) -> str:
        """Returns the scripted scrollback."""
        return self._screen

    async def windows(self) -> list[str]:
        """Returns the scripted lines."""
        return self._lines


async def call(app: FakeApp, name: str, args: dict, read_chars: int = 100) -> str:
    """Runs the tool named `name` and returns its text."""
    definition = next(
        item for item in served(TerminalTools(app, read_chars).tools()) if item.name == name
    )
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


async def test_read_returns_the_scrollback_text():
    app = FakeApp(screen="$ git status\nclean\n\n")
    assert await call(app, "terminal_read", {"window": 412}) == "$ git status\nclean"


async def test_read_clips_the_front_of_a_long_scrollback():
    app = FakeApp(screen="a" * 30 + "b" * 10)
    reply = await call(app, "terminal_read", {"window": 412}, read_chars=10)
    assert reply == "[30 earlier characters clipped]\n" + "b" * 10


async def test_read_says_when_the_window_is_empty():
    assert await call(FakeApp(), "terminal_read", {"window": 412}) == (
        "Terminal window 412 holds no text."
    )
