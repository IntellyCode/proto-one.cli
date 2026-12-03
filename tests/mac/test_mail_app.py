import asyncio

import pytest

from jarvis.mac.access_error import AccessError
from jarvis.mac.mail_app import MailApp
from jarvis.mac.osa_error import OsaError


class FakeRunner:
    """Stand-in for `OsaRunner` that replays scripted answers and records every call."""

    def __init__(self, outputs: list[str | Exception] | None = None):
        self._outputs = list(outputs or [])
        self.calls: list[tuple[str, tuple[str, ...], float | None]] = []

    async def jxa(self, script: str, *args: str, timeout_s: float | None = None) -> str:
        """Returns the next scripted answer, raising it when it is an exception."""
        self.calls.append((script, args, timeout_s))
        if not self._outputs:
            return ""
        value = self._outputs.pop(0)
        if isinstance(value, Exception):
            raise value
        return value


class FakeLauncher:
    """Stand-in for `AppLauncher` that records each app it is asked to start."""

    def __init__(self, starts: bool = True):
        self._starts = starts
        self.ensured: list[str] = []

    async def ensure(self, bundle_id: str) -> bool:
        """Records the bundle and returns the scripted answer."""
        self.ensured.append(bundle_id)
        return self._starts


class FakeClock:
    """Stand-in for the monotonic clock that advances `step` on every read."""

    def __init__(self, step: float = 0.0):
        self._now = 0.0
        self._step = step

    def __call__(self) -> float:
        """Returns the current time and moves the clock on by `step`."""
        now = self._now
        self._now += self._step
        return now


def app(
    runner: FakeRunner,
    launcher: FakeLauncher | None = None,
    timeout_s: float = 480.0,
    clock: FakeClock | None = None,
) -> MailApp:
    """Builds a `MailApp` over the fakes with the configured limits."""
    return MailApp(
        runner,
        launcher or FakeLauncher(),
        timeout_s=timeout_s,
        poll_s=0.01,
        clock=FakeClock() if clock is None else clock,
    )


class OverlapRunner(FakeRunner):
    """Runner that records the most scripts running at once."""

    def __init__(self):
        super().__init__()
        self.running = 0
        self.peak = 0

    async def jxa(self, script: str, *args: str, timeout_s: float | None = None) -> str:
        """Holds the script open for a moment while counting the overlap."""
        self.running += 1
        self.peak = max(self.peak, self.running)
        await asyncio.sleep(0.01)
        self.running -= 1
        return ""


async def test_parallel_asks_run_one_script_at_a_time():
    runner = OverlapRunner()
    mail = app(runner)
    await asyncio.gather(*(mail.ask("s", str(i)) for i in range(5)))
    assert runner.peak == 1


async def test_start_launches_mail_hidden():
    launcher = FakeLauncher()
    await app(FakeRunner(), launcher).start()
    assert launcher.ensured == ["com.apple.mail"]


async def test_start_names_the_wait_when_mail_misses_its_deadline():
    launcher = FakeLauncher(starts=False)
    with pytest.raises(AccessError, match="still starting"):
        await app(FakeRunner(), launcher).start()
    assert launcher.ensured == ["com.apple.mail"]


async def test_ask_passes_the_call_limit():
    runner = FakeRunner(["ok"])
    await app(runner).ask("script", "one", timeout_s=2.5)
    assert runner.calls == [("script", ("one",), 2.5)]


async def test_a_missing_account_is_named():
    missing = OsaError("execution error: Error: NO_ACCOUNT (-1728)")
    runner = FakeRunner([missing])
    with pytest.raises(ValueError, match="No account named work."):
        await app(runner).ask("script", "work", "Inbox")


async def test_a_missing_draft_or_saved_draft_is_named():
    with pytest.raises(ValueError, match="open draft has that position and subject"):
        await app(FakeRunner([OsaError("execution error: Error: NO_DRAFT (-1728)")])).ask("s")
    with pytest.raises(ValueError, match="No saved draft has that id"):
        await app(FakeRunner([OsaError("execution error: Error: NO_SAVED_DRAFT (-1728)")])).ask("s")


async def test_a_loading_inbox_is_asked_again():
    loading = OsaError("execution error: Mail got an error: Invalid index. (-1719)")
    runner = FakeRunner([loading, "done"])
    assert await app(runner).ask_loaded("script", "a", "b") == "done"
    assert len(runner.calls) == 2


async def test_a_1743_error_raises_access_error_naming_automation():
    denied = OsaError("execution error: Not authorized to send Apple events. (-1743)")
    runner = FakeRunner([denied])
    with pytest.raises(AccessError, match="Automation"):
        await app(runner).ask("script")
