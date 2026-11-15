from jarvis.mac.focus_keeper import FRONT, RAISE, FocusKeeper
from jarvis.mac.osa_error import OsaError


class FakeRunner:
    """Stand-in for `OsaRunner` that answers each script and records every call."""

    def __init__(self, outputs: dict[str, str], errors: dict[str, Exception] | None = None):
        self._outputs = outputs
        self._errors = errors or {}
        self.calls = []

    async def jxa(self, script: str, *args: str) -> str:
        """Records the call and returns the scripted answer for `script`."""
        self.calls.append((script, args))
        if script in self._errors:
            raise self._errors[script]
        return self._outputs.get(script, "")


async def test_front_parses_the_pid_and_the_bundle():
    runner = FakeRunner({FRONT: "501\tcom.apple.Terminal"})
    keeper = FocusKeeper(runner)
    assert await keeper.front() == (501, "com.apple.Terminal")
    assert runner.calls == [(FRONT, ())]


async def test_no_front_process_reads_none():
    runner = FakeRunner({FRONT: ""})
    keeper = FocusKeeper(runner)
    assert await keeper.front() is None


async def test_the_front_goes_back_when_the_app_came_forward():
    runner = FakeRunner({FRONT: "77\tcom.spotify.client"})
    keeper = FocusKeeper(runner)
    assert await keeper.restore((501, "com.apple.Terminal"), "com.spotify.client") is True
    assert (RAISE, ("501",)) in runner.calls


async def test_an_unreadable_front_reads_none():
    runner = FakeRunner({}, {FRONT: OsaError("Not authorized to send Apple events (-1743)")})
    keeper = FocusKeeper(runner)
    assert await keeper.front() is None
