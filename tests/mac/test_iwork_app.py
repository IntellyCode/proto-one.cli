import pytest

from jarvis.mac.access_error import AccessError
from jarvis.mac.iwork.iwork_app import IWorkApp
from jarvis.mac.osa_error import OsaError
from jarvis.mac.scripted_app import ScriptedApp


class FakeRunner:
    """Stand-in for `OsaRunner` that replays one answer and records every call."""

    def __init__(self, output: str | Exception = ""):
        self._output = output
        self.calls: list[tuple[str, tuple[str, ...], float | None]] = []

    async def jxa(self, script: str, *args: str, timeout_s: float | None = None) -> str:
        """Records the call and returns the answer, raising it when it is an exception."""
        self.calls.append((script, args, timeout_s))
        if isinstance(self._output, Exception):
            raise self._output
        return self._output


class FakeLauncher:
    """Stand-in for `AppLauncher` with a scripted start."""

    def __init__(self, starts: bool = True):
        self._starts = starts

    async def ensure(self, bundle_id: str) -> bool:
        """Returns the scripted start."""
        return self._starts


def iwork(name: str, runner: FakeRunner, launcher: FakeLauncher) -> IWorkApp:
    """Returns the iWork app `name` over the fakes, with a two-minute limit."""
    bundle = f"com.apple.iWork.{name}"
    return IWorkApp(ScriptedApp(name, bundle, runner, launcher, keeper=None))


async def test_run_passes_the_bundle_and_the_arguments_as_argv():
    runner = FakeRunner("done")
    app = iwork("Pages", runner, FakeLauncher())
    assert await app.run("SCRIPT", "/w/a.pages", "-x") == "done"
    assert runner.calls == [("SCRIPT", ("com.apple.iWork.Pages", "/w/a.pages", "-x"), 120.0)]


async def test_a_refused_automation_names_the_grant():
    app = iwork("Numbers", FakeRunner(OsaError("Not authorised (-1743)")), FakeLauncher())
    with pytest.raises(AccessError, match="Automation of Numbers"):
        await app.run("SCRIPT")


async def test_a_marked_error_answers_its_line():
    error = OsaError("execution error: Error: Error: JARVIS:No slide 9. (-2700)")
    app = iwork("Keynote", FakeRunner(error), FakeLauncher())
    with pytest.raises(ValueError, match=r"^No slide 9\.$"):
        await app.run("SCRIPT")


async def test_an_app_that_misses_its_start_answers_the_start_line():
    runner = FakeRunner()
    app = iwork("Pages", runner, FakeLauncher(starts=False))
    with pytest.raises(AccessError, match="still starting"):
        await app.run("SCRIPT")
    assert runner.calls == []
