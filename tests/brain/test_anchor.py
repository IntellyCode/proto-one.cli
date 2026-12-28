import asyncio

from jarvis.brain.anchor import Anchor


class Session:
    """Session stand-in that records its forks and how it ends; `failures` forks raise first."""

    def __init__(self, session_id: str = "s-1", failures: int = 0):
        self.session_id = session_id
        self.point = (session_id, "u-0")
        self.failures = failures
        self.forks: list[Session] = []
        self.closed = False
        self.discarded = False

    async def fork(self, point: tuple[str, str]) -> "Session":
        """Opens a fork, or raises while failures are left."""
        if self.failures:
            self.failures -= 1
            raise ConnectionError("unreachable")
        self.forks.append(Session(f"{self.session_id}-fork"))
        return self.forks[-1]

    async def close(self):
        """Marks the session closed."""
        self.closed = True

    async def discard(self):
        """Marks the session closed and its transcript deleted."""
        self.closed = self.discarded = True


def held(session: Session) -> Anchor:
    anchor = Anchor()
    anchor.hold(session, 0, [])
    return anchor


async def test_the_waiting_fork_serves_the_rewind():
    session = Session()
    anchor = held(session)
    anchor.prepare(session)
    fork = await anchor.take(session, anchor.point)
    assert session.forks == [fork]
    assert not anchor.waiting
    await anchor.close()
    assert not fork.closed


async def test_an_unused_fork_is_discarded_when_the_words_stand():
    session = Session()
    anchor = held(session)
    anchor.add("a line", ["said a line"], [])
    anchor.prepare(session)
    await asyncio.sleep(0)
    assert anchor.settle() == ["said a line"]
    await anchor.close()
    assert session.forks[0].discarded


async def test_a_fork_still_opening_at_shutdown_is_discarded():
    session = Session()
    anchor = held(session)
    anchor.prepare(session)
    await anchor.close()
    assert session.forks[0].discarded


async def test_a_fork_is_tried_twice():
    once, twice = Session(failures=1), Session(failures=2)
    assert await held(once).take(once, once.point) is once.forks[0]
    assert await held(twice).take(twice, twice.point) is None


async def test_dropped_words_hand_back_the_catch_up_lines_and_are_repeated_no_more():
    anchor = held(Session())
    anchor.add("caught up\nwords", ["said words"], ["caught up"])
    assert anchor.forget() == ["caught up"]
    assert anchor.texts == [] and anchor.settle() == []
