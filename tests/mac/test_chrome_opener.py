import asyncio
from pathlib import Path

import pytest

from jarvis.mac.app_launcher import RUNNING, AppLauncher
from jarvis.mac.chrome.chrome_opener import HOST, LAUNCH, ChromeOpener
from jarvis.mac.focus_keeper import FocusKeeper
from jarvis.mac.osa_error import OsaError


class FakeRunner:
    """Stand-in for `OsaRunner` that plays Chrome's running state and records every call."""

    def __init__(self, states: list[str], hosts: list[str | None]):
        self._states = states
        self._hosts = hosts
        self.reads = 0
        self.scripts: list[tuple[str, tuple[str, ...]]] = []
        self.commands: list[tuple[str, ...]] = []

    async def jxa(self, script: str, *args: str) -> str:
        """Records the script and answers a state read from its scripted list."""
        self.scripts.append((script, args))
        if script == LAUNCH:
            return "ok"
        value = self._states[min(self.reads, len(self._states) - 1)]
        self.reads += 1
        return value

    async def run(self, *command: str) -> str:
        """Records the host check and answers from its scripted list."""
        self.commands.append(command)
        index = sum(1 for name, *_ in self.commands if name == "pgrep")
        host = self._hosts[min(index - 1, len(self._hosts) - 1)]
        if host is None:
            raise OsaError("")
        return host


class FakeLaunchFailureRunner(FakeRunner):
    """Stand-in for `OsaRunner` that raises when it launches Chrome."""

    async def jxa(self, script: str, *args: str) -> str:
        """Raises at the launch and answers state reads from the scripted list."""
        if script == LAUNCH:
            raise OsaError("boom")
        return await super().jxa(script, *args)


class FakeKeeper(FocusKeeper):
    """Stand-in for `FocusKeeper` that answers a set front app and records restores."""

    def __init__(self, before: tuple[int, str] | None = (10, "com.apple.Safari")):
        super().__init__(None)
        self.before = before
        self.reads = 0
        self.restores: list[tuple[tuple[int, str] | None, str]] = []

    async def front(self) -> tuple[int, str] | None:
        """Returns the set front app and counts the read."""
        self.reads += 1
        return self.before

    async def restore(self, before, app_bundle) -> bool:
        """Records the restore and reports it done."""
        self.restores.append((before, app_bundle))
        return True


class FakeClock:
    """A clock that moves one second forward on every call."""

    def __init__(self):
        self._now = 0.0

    def __call__(self) -> float:
        """Returns the current time and moves one second forward."""
        value = self._now
        self._now += 1.0
        return value


class FakeBridge:
    """Stand-in for `ChromeBridge` that answers a set listing and records each call."""

    def __init__(self, listed: bool = True):
        self.answer = listed
        self.deadlines: list[float] = []

    async def listed(self, deadline_s: float) -> bool:
        """Records the deadline and returns the set answer."""
        self.deadlines.append(deadline_s)
        return self.answer


def opener(
    runner: FakeRunner,
    keeper: FakeKeeper,
    sockets: Path,
    clock=None,
    deadline_s: float = 5.0,
    bridge: FakeBridge | None = None,
) -> ChromeOpener:
    clock = clock or FakeClock()
    launcher = AppLauncher(runner, poll_s=0.0, deadline_s=deadline_s, clock=clock)
    return ChromeOpener(
        runner,
        launcher,
        keeper,
        "com.google.Chrome",
        0.0,
        deadline_s,
        sockets,
        bridge or FakeBridge(),
        clock=clock,
    )


async def test_a_running_chrome_with_its_socket_returns_at_once(tmp_path: Path):
    (tmp_path / "4242.sock").touch()
    runner = FakeRunner(["true"], ["4242"])
    keeper = FakeKeeper()
    bridge = FakeBridge()
    assert await opener(runner, keeper, tmp_path, bridge=bridge).ready() is True
    assert bridge.deadlines == []
    assert [script for script, _ in runner.scripts] == [RUNNING]
    assert keeper.reads == 0
    assert runner.commands == [("pgrep", "-f", HOST)]


async def test_a_closed_chrome_is_launched_and_the_front_restored(tmp_path: Path):
    (tmp_path / "4242.sock").touch()
    runner = FakeRunner(["false", "true"], ["4242"])
    keeper = FakeKeeper((10, "com.apple.Safari"))
    bridge = FakeBridge()
    assert await opener(runner, keeper, tmp_path, bridge=bridge).ready() is True
    assert len(bridge.deadlines) == 1
    assert keeper.reads == 1
    assert (LAUNCH, ("com.google.Chrome",)) in runner.scripts
    assert runner.reads == 2
    assert keeper.restores == [((10, "com.apple.Safari"), "com.google.Chrome")]


async def test_a_socket_without_the_listed_browser_is_not_ready(tmp_path: Path):
    (tmp_path / "4242.sock").touch()
    runner = FakeRunner(["false", "true"], ["4242"])
    keeper = FakeKeeper((10, "com.apple.Safari"))
    bridge = FakeBridge(listed=False)
    assert await opener(runner, keeper, tmp_path, bridge=bridge).ready() is False
    assert keeper.restores == [((10, "com.apple.Safari"), "com.google.Chrome")]


async def test_the_front_returns_when_chrome_never_connects(tmp_path: Path):
    runner = FakeRunner(["false"], [None])
    keeper = FakeKeeper((10, "com.apple.Safari"))
    assert await opener(runner, keeper, tmp_path, deadline_s=3.0).ready() is False
    assert keeper.reads == 1
    assert runner.reads > 1
    assert keeper.restores == [((10, "com.apple.Safari"), "com.google.Chrome")]


async def test_the_front_returns_when_the_launch_raises(tmp_path: Path):
    runner = FakeLaunchFailureRunner(["false"], [None])
    keeper = FakeKeeper((10, "com.apple.Safari"))
    with pytest.raises(OsaError):
        await opener(runner, keeper, tmp_path).ready()
    assert keeper.restores == [((10, "com.apple.Safari"), "com.google.Chrome")]


async def test_the_front_returns_when_the_wait_is_cancelled(tmp_path: Path, monkeypatch):
    entered = asyncio.Event()
    blocked = asyncio.Event()

    async def fake_sleep(_seconds: float):
        entered.set()
        await blocked.wait()

    monkeypatch.setattr(asyncio, "sleep", fake_sleep)
    runner = FakeRunner(["false"], [None])
    keeper = FakeKeeper((10, "com.apple.Safari"))
    chrome = opener(runner, keeper, tmp_path, deadline_s=3.0)
    task = asyncio.create_task(chrome.ready())
    await asyncio.wait_for(entered.wait(), 1)
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    assert keeper.restores == [((10, "com.apple.Safari"), "com.google.Chrome")]
