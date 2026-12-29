import pytest

from jarvis.mac.terminal.terminal_app import ENTER, OPEN, RAISE, TEXT, WINDOWS, TerminalApp
from tests.mac.script_fake import ScriptedMac, scripted


def terminal(answer: str) -> tuple[TerminalApp, ScriptedMac]:
    """Returns the adapter over a Mac that answers every script with `answer`, and its calls."""
    app, mac = scripted("Terminal", "com.apple.Terminal")
    mac.rule("tell application", answer)
    return TerminalApp(app), mac


async def test_open_passes_folder_and_command_as_argv_and_returns_the_window_id():
    app, mac = terminal("412")
    assert await app.open("/Users/a/it's here", "claude") == 412
    assert mac.scripts == [(OPEN, ("/Users/a/it's here", "claude"))]


async def test_enter_targets_the_window_by_id():
    app, mac = terminal("ok")
    await app.enter(412, "yes")
    assert mac.scripts == [(ENTER, ("412", "yes"))]


async def test_windows_returns_one_line_per_window():
    app, mac = terminal("412\tclaude\ttrue\n413\tzsh\tfalse")
    assert await app.windows() == ["412\tclaude\ttrue", "413\tzsh\tfalse"]
    assert mac.scripts == [(WINDOWS, ())]


async def test_raise_last_targets_the_window_last_opened_or_entered():
    app, mac = terminal("412")
    with pytest.raises(ValueError, match="nothing in Terminal"):
        await app.raise_last()
    await app.open("/tmp", "")
    await app.enter(413, "yes")
    await app.raise_last()
    assert mac.scripts[-1] == (RAISE, ("413",))


async def test_text_reads_the_scrollback_of_the_window_by_id():
    app, mac = terminal("$ ls\nfile")
    assert await app.text(412) == "$ ls\nfile"
    assert mac.scripts == [(TEXT, ("412",))]


def test_the_open_script_leaves_terminal_behind_and_reads_the_new_tabs_window():
    assert "activate" not in OPEN
    assert "set newTab to do script shellLine" in OPEN
    assert "if selected tab of w is newTab" in OPEN
