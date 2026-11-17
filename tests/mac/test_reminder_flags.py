import pytest

from jarvis.mac.access_error import AccessError
from jarvis.mac.osa_error import OsaError
from jarvis.mac.reminder_flags import BUNDLE, FLAG, FLAGGED, ReminderFlags


class FakeRunner:
    """An osascript runner that replays one reply or raises one error."""

    def __init__(self, reply: str = "true", error: Exception | None = None):
        self._reply = reply
        self._error = error
        self.calls: list[tuple[str, tuple[str, ...]]] = []

    async def jxa(self, script: str, *args: str, timeout_s: float | None = None) -> str:
        """Records the call and returns the scripted reply."""
        self.calls.append((script, args))
        if self._error is not None:
            raise self._error
        return self._reply


class FakeLauncher:
    """An app launcher reporting whether Reminders comes up."""

    def __init__(self, ready: bool = True):
        self.ready = ready
        self.ensured: list[str] = []

    async def ensure(self, bundle_id: str) -> bool:
        """Records the bundle and reports the scripted state."""
        self.ensured.append(bundle_id)
        return self.ready


class FakeKeeper:
    """A focus keeper that reads a front and records every restore."""

    def __init__(self):
        self.restored: list[tuple[object, str]] = []

    async def front(self) -> tuple[int, str]:
        """Returns the frontmost process."""
        return 42, "com.apple.Safari"

    async def restore(self, before, app_bundle: str) -> bool:
        """Records the restore."""
        self.restored.append((before, app_bundle))
        return True


def build(
    reply: str = "true", error: Exception | None = None, ready: bool = True
) -> tuple[ReminderFlags, FakeRunner, FakeLauncher, FakeKeeper]:
    """Returns the flags over fresh fakes and the fakes."""
    runner = FakeRunner(reply, error)
    launcher = FakeLauncher(ready)
    keeper = FakeKeeper()
    return ReminderFlags(runner, launcher, keeper), runner, launcher, keeper


async def test_set_gives_the_flag_and_returns_true():
    flags, runner, launcher, keeper = build()
    assert await flags.set("R-1", "Groceries", "Milk", True) is True
    assert runner.calls == [(FLAG, ("R-1", "Groceries", "Milk", "true"))]
    assert launcher.ensured == [BUNDLE]
    assert keeper.restored == [((42, "com.apple.Safari"), BUNDLE)]


async def test_flagged_returns_the_eventkit_ids_in_one_call():
    reply = '["x-apple-reminder://R-1","x-apple-reminder://R-7"]'
    flags, runner, launcher, keeper = build(reply=reply)
    assert await flags.flagged() == {"R-1", "R-7"}
    assert runner.calls == [(FLAGGED, ())]
    assert launcher.ensured == [BUNDLE]
    assert keeper.restored == [((42, "com.apple.Safari"), BUNDLE)]


async def test_set_clears_the_flag_and_returns_false():
    flags, runner, _, _ = build(reply="false")
    assert await flags.set("R-1", "Groceries", "Milk", False) is False
    assert runner.calls == [(FLAG, ("R-1", "Groceries", "Milk", "false"))]


async def test_a_missing_reminder_names_the_list():
    flags, _, _, keeper = build(error=OsaError("Error: NO_REMINDER"))
    with pytest.raises(
        ValueError,
        match="No reminder named Milk with the identifier R-9 is in the list Groceries",
    ):
        await flags.set("R-9", "Groceries", "Milk", True)
    assert keeper.restored == [((42, "com.apple.Safari"), BUNDLE)]


async def test_automation_denied_raises_the_grant_line():
    flags, _, _, _ = build(error=OsaError("execution error: Not authorized. (-1743)"))
    with pytest.raises(AccessError, match="Automation of Reminders for Terminal is off"):
        await flags.set("R-1", "Groceries", "Milk", True)
