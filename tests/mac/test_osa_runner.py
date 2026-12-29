import asyncio

import pytest

from jarvis.mac.osa_error import OsaError
from jarvis.mac.osa_runner import OsaRunner


class FakeProcess:
    """A child process whose output, exit code, kills and waits the test records."""

    def __init__(
        self,
        stdout: bytes = b"",
        stderr: bytes = b"",
        returncode: int = 0,
        block: asyncio.Event | None = None,
    ):
        self._stdout = stdout
        self._stderr = stderr
        self._block = block
        self.returncode = returncode
        self.killed = 0
        self.waited = 0

    async def communicate(self) -> tuple[bytes, bytes]:
        """Returns the scripted output, waiting on `block` first when one is set."""
        if self._block is not None:
            await self._block.wait()
        return self._stdout, self._stderr

    def kill(self):
        """Records the kill."""
        self.killed += 1

    async def wait(self):
        """Records the wait."""
        self.waited += 1


def spawner(process: FakeProcess, commands: list[tuple[str, ...]]):
    async def spawn(*command: str, **kwargs):
        commands.append(command)
        return process

    return spawn


async def test_jxa_passes_the_script_and_argv():
    commands = []
    runner = OsaRunner(1.0, spawn=spawner(FakeProcess(stdout=b"7\n"), commands))
    assert await runner.jxa("script", "arg") == "7"
    assert commands == [("osascript", "-l", "JavaScript", "-e", "script", "--", "arg")]


async def test_a_dash_argument_follows_the_option_end():
    commands = []
    runner = OsaRunner(1.0, spawn=spawner(FakeProcess(), commands))
    await runner.jxa("script", "-eX")
    await runner.applescript("script", "-eX")
    assert commands == [
        ("osascript", "-l", "JavaScript", "-e", "script", "--", "-eX"),
        ("osascript", "-e", "script", "--", "-eX"),
    ]


async def test_a_non_zero_exit_raises_with_stderr():
    runner = OsaRunner(1.0, spawn=spawner(FakeProcess(stderr=b"boom\n", returncode=1), []))
    with pytest.raises(OsaError, match="boom"):
        await runner.jxa("script")


async def test_a_child_past_the_limit_is_killed():
    process = FakeProcess(block=asyncio.Event())
    runner = OsaRunner(0.05, spawn=spawner(process, []))
    with pytest.raises(TimeoutError):
        await runner.jxa("script")
    assert process.killed == 1
    assert process.waited == 1


async def test_a_per_call_timeout_ends_the_child_sooner():
    process = FakeProcess(block=asyncio.Event())
    runner = OsaRunner(10.0, spawn=spawner(process, []))
    with pytest.raises(TimeoutError):
        await runner.jxa("script", timeout_s=0.05)
    assert process.killed == 1
    assert process.waited == 1


async def test_a_cancelled_call_kills_its_child():
    process = FakeProcess(block=asyncio.Event())
    runner = OsaRunner(10.0, spawn=spawner(process, []))
    task = asyncio.create_task(runner.jxa("script"))
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert process.killed == 1
    assert process.waited == 1


async def test_launch_hidden_adds_j():
    commands = []
    runner = OsaRunner(1.0, spawn=spawner(FakeProcess(), commands))
    await runner.launch("com.apple.mail", hidden=True)
    assert commands == [("open", "-g", "-j", "-b", "com.apple.mail")]


async def test_launch_shown_has_only_g():
    commands = []
    runner = OsaRunner(1.0, spawn=spawner(FakeProcess(), commands))
    await runner.launch("com.apple.mail", hidden=False)
    assert commands == [("open", "-g", "-b", "com.apple.mail")]


async def test_a_real_child_runs():
    assert await OsaRunner(10).run("node", "-e", "console.log(1+1)") == "2"
