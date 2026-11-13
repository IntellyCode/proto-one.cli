import asyncio

from jarvis.app.reload_watch import ReloadWatch


async def until(condition, timeout: float = 2.0) -> None:
    """Waits for `condition` to hold, checking every millisecond, and asserts before `timeout`."""
    deadline = asyncio.get_running_loop().time() + timeout
    while not condition():
        assert asyncio.get_running_loop().time() < deadline
        await asyncio.sleep(0.001)


class Rig:
    """The watch over fake callbacks that record what it does."""

    def __init__(self, errors: list[str | None]):
        self.errors = errors
        self.requests = asyncio.Queue[None]()
        self.idle = True
        self.idle_reads = 0
        self.checks = 0
        self.shown: list[str] = []
        self.cleared = 0
        self.watch = ReloadWatch(
            self.requests.get, self.is_idle, self.check, self.shown.append, self.clear, 0.01
        )

    async def check(self) -> str | None:
        """Returns the next scripted error."""
        self.checks += 1
        return self.errors.pop(0)

    def is_idle(self) -> bool:
        """Counts the read and returns `idle`."""
        self.idle_reads += 1
        return self.idle

    def clear(self):
        """Counts the clears."""
        self.cleared += 1


async def test_a_passing_check_ends_the_watch_once_the_turn_is_idle():
    """A request waits for the idle turn.

    The watch reads the turn twice before the turn turns idle.
    """
    rig = Rig([None])
    rig.idle = False
    run = asyncio.create_task(rig.watch.run())
    rig.requests.put_nowait(None)
    await until(lambda: rig.idle_reads >= 2)
    assert (rig.checks, run.done()) == (0, False)
    rig.idle = True
    await asyncio.wait_for(run, 1.0)
    assert (rig.checks, rig.shown) == (1, [])


async def test_a_turn_that_starts_during_the_check_holds_the_reload_until_it_ends():
    rig = Rig([None])
    check = rig.check

    async def busy_check() -> str | None:
        rig.idle = False
        return await check()

    rig.watch._check = busy_check
    run = asyncio.create_task(rig.watch.run())
    rig.requests.put_nowait(None)
    await until(lambda: rig.checks == 1)
    assert not run.done()
    rig.idle = True
    await asyncio.wait_for(run, 1.0)


async def test_a_failing_check_shows_its_error_and_the_watch_waits_for_the_next_request():
    rig = Rig(["SyntaxError: invalid syntax", None])
    run = asyncio.create_task(rig.watch.run())
    rig.requests.put_nowait(None)
    await until(lambda: bool(rig.shown))
    assert rig.shown == ["Reload cancelled: SyntaxError: invalid syntax"]
    assert (rig.cleared, run.done()) == (1, False)
    rig.requests.put_nowait(None)
    await asyncio.wait_for(run, 1.0)
    assert rig.checks == 2
