import json

import pytest

from jarvis.mac.access_error import AccessError
from jarvis.mac.osa_error import OsaError
from jarvis.mac.safari_app import BUNDLE, CLOSED, NAVIGATE, OPEN, PAGE, TABS, SafariApp


class FakeRunner:
    """Stand-in for `OsaRunner` that replays scripted answers and records every call."""

    def __init__(self, outputs: list[str | Exception]):
        self._outputs = list(outputs)
        self.calls: list[tuple[str, tuple[str, ...]]] = []

    async def jxa(self, script: str, *args: str) -> str:
        """Returns the next scripted answer, raising it when it is an exception."""
        self.calls.append((script, args))
        value = self._outputs.pop(0)
        if isinstance(value, Exception):
            raise value
        return value


class FakeLauncher:
    """Stand-in for `AppLauncher` that records each app it starts."""

    def __init__(self):
        self.ensured: list[str] = []

    async def ensure(self, bundle_id: str) -> bool:
        """Records the bundle and reports it running."""
        self.ensured.append(bundle_id)
        return True


class FakeKeeper:
    """Stand-in for `FocusKeeper` that answers Terminal in front and records restores."""

    def __init__(self):
        self.restored: list[tuple[tuple[int, str] | None, str]] = []

    async def front(self) -> tuple[int, str] | None:
        """Returns Terminal as the front app."""
        return 1, "com.apple.Terminal"

    async def restore(self, before, app_bundle) -> bool:
        """Records the restore."""
        self.restored.append((before, app_bundle))
        return True


def safari(outputs: list[str | Exception]) -> tuple[SafariApp, FakeRunner, FakeKeeper]:
    """Builds `SafariApp` over the fakes."""
    runner, keeper = FakeRunner(outputs), FakeKeeper()
    return SafariApp(runner, FakeLauncher(), keeper), runner, keeper


async def test_tabs_parse_every_window_tab():
    tabs = [{"window": 7, "tab": 1, "title": "Docs", "url": "https://a.org", "current": True}]
    app, runner, _ = safari([json.dumps(tabs)])
    [tab] = await app.tabs()
    assert (tab.ref, tab.title, tab.current) == ("7:1", "Docs", True)
    assert runner.calls == [(TABS, ())]


async def test_a_tab_name_and_page_code_reach_the_script_as_argv():
    app, runner, _ = safari(["42"])
    assert await app.page("7:3", "document.title") == "42"
    assert runner.calls == [(PAGE, ("7", "3", "document.title"))]


async def test_the_front_tab_is_two_empty_arguments():
    item = {"window": 7, "tab": 2, "title": "", "url": "https://b.org", "current": True}
    app, runner, _ = safari([json.dumps(item)])
    await app.navigate("", "https://b.org")
    assert runner.calls == [(NAVIGATE, ("", "", "https://b.org"))]


async def test_a_malformed_tab_name_answers_the_form():
    app, _, _ = safari([])
    with pytest.raises(ValueError, match="window:tab"):
        await app.page("tab two", "1")


async def test_a_closed_safari_and_automation_off_raise_access_errors():
    app, _, _ = safari([CLOSED, OsaError("Not authorized (-1743)")])
    with pytest.raises(AccessError, match="safari_open"):
        await app.tabs()
    with pytest.raises(AccessError, match="Automation"):
        await app.tabs()


async def test_open_makes_jarvis_window_then_adds_tabs_to_it_with_focus_restored():
    first = json.dumps({"window": 9, "tab": 1, "url": "https://a.org"})
    second = json.dumps({"window": 9, "tab": 2, "url": "https://b.org"})
    app, runner, keeper = safari([first, second])
    tab = await app.open("https://a.org")
    await app.open("https://b.org")
    assert runner.calls == [(OPEN, ("https://a.org", "")), (OPEN, ("https://b.org", "9"))]
    assert keeper.restored == [((1, "com.apple.Terminal"), BUNDLE)] * 2
    assert app.owns(tab)
    assert not app.owns(tab.model_copy(update={"window": 3}))
