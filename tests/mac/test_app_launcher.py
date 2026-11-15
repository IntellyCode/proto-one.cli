from jarvis.mac.app_launcher import AppLauncher


class FakeRunner:
    """Stand-in for `OsaRunner` that replays scripted `running` answers and records launches."""

    def __init__(self, outputs: list[str]):
        self._outputs = outputs
        self.reads = 0
        self.launches = []

    async def jxa(self, script: str, *args: str) -> str:
        """Returns the scripted answer for this read, repeating the last answer."""
        value = self._outputs[min(self.reads, len(self._outputs) - 1)]
        self.reads += 1
        return value

    async def launch(self, bundle_id: str, hidden: bool):
        """Records the launch."""
        self.launches.append((bundle_id, hidden))


class FakeClock:
    """A clock that moves one second forward on every call."""

    def __init__(self):
        self._now = 0.0

    def __call__(self) -> float:
        """Returns the current time and moves one second forward."""
        value = self._now
        self._now += 1.0
        return value


async def test_a_read_leaves_a_closed_app_closed():
    runner = FakeRunner(["false"])
    launcher = AppLauncher(runner, poll_s=0.0, deadline_s=1.0)
    assert await launcher.running("com.apple.mail") is False
    assert runner.launches == []


async def test_ensure_launches_hidden_and_waits():
    runner = FakeRunner(["false", "false", "true"])
    launcher = AppLauncher(runner, poll_s=0.0, deadline_s=1.0)
    assert await launcher.ensure("com.apple.mail") is True
    assert runner.launches == [("com.apple.mail", True)]


async def test_ensure_gives_up_at_the_deadline():
    runner = FakeRunner(["false"])
    launcher = AppLauncher(runner, poll_s=0.0, deadline_s=3.0, clock=FakeClock())
    assert await launcher.ensure("com.apple.mail") is False
    assert runner.reads <= 4


async def test_a_running_app_is_left_as_it_is():
    runner = FakeRunner(["true"])
    launcher = AppLauncher(runner, poll_s=0.0, deadline_s=1.0)
    assert await launcher.ensure("com.apple.mail") is True
    assert runner.launches == []
