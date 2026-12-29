import pytest

from jarvis.mac.app_front import ACTIVATE, AppFront
from jarvis.mac.app_front_tools import AppFrontTools
from tests.fakes.served import served


class FakeRunner:
    """Stand-in for `OsaRunner` that records AppleScript calls."""

    def __init__(self):
        self.calls: list[tuple[str, tuple[str, ...]]] = []

    async def applescript(self, script: str, *args: str) -> str:
        """Records the call."""
        self.calls.append((script, args))
        return "ok"


class FakeLauncher:
    """Stand-in for `AppLauncher` with a fixed set of running bundles."""

    def __init__(self, running: set[str]):
        self._running = running

    async def running(self, bundle_id: str) -> bool:
        """Returns whether the bundle is in the set."""
        return bundle_id in self._running


class FakeWindow:
    """Stand-in for `SafariApp` and `TerminalApp` that counts raises."""

    def __init__(self):
        self.raised = 0

    async def raise_own(self):
        """Counts a raise."""
        self.raised += 1

    async def raise_last(self):
        """Counts a raise."""
        self.raised += 1


def front(running: set[str]) -> tuple[AppFront, FakeRunner, FakeWindow, FakeWindow]:
    runner, safari, terminal = FakeRunner(), FakeWindow(), FakeWindow()
    app = AppFront(runner, FakeLauncher(running), {"Mail": "com.apple.mail"}, safari, terminal)
    return app, runner, safari, terminal


async def test_safari_and_terminal_raise_their_own_windows():
    app, runner, safari, terminal = front(set())
    assert await app.show("safari") == "Safari" and await app.show("Terminal") == "Terminal"
    assert (safari.raised, terminal.raised, runner.calls) == (1, 1, [])


async def test_a_running_app_activates_by_bundle_id():
    app, runner, _, _ = front({"com.apple.mail"})
    assert await app.show("MAIL") == "Mail"
    assert runner.calls == [(ACTIVATE, ("com.apple.mail",))]


async def test_a_closed_app_launches_and_comes_forward_through_activate():
    app, runner, _, _ = front(set())
    assert await app.show("Mail") == "Mail"
    assert runner.calls == [(ACTIVATE, ("com.apple.mail",))]


async def test_an_unknown_app_lists_the_served_names():
    app, _, _, _ = front(set())
    with pytest.raises(ValueError, match="Mail, Safari, Terminal"):
        await app.show("Chess")


async def test_the_tool_answers_in_text_and_names_the_apps_in_its_schema():
    app, _, safari, _ = front(set())
    (definition,) = served(AppFrontTools(app).tools())
    assert definition.input_schema["properties"]["app"]["enum"] == ["Mail", "Safari", "Terminal"]
    reply = await definition.handler({"app": "Safari"})
    assert reply["content"][0]["text"] == "Safari is in front." and safari.raised == 1
    reply = await definition.handler({"app": "Chess"})
    assert "is none of them" in reply["content"][0]["text"]
