import asyncio

from jarvis.brain.reply import Reply
from jarvis.brain.session_fork import SessionFork


class StubSession:
    """`ResponderSession` stand-in that records its discard."""

    def __init__(self):
        self.session_id = "S-stub"
        self.closed = False
        self.kept = False

    async def discard(self):
        """Marks the session closed and its transcript deleted."""
        self.closed = True

    async def close(self):
        """Marks the session closed and its transcript kept."""
        self.closed = True
        self.kept = True


def reply() -> Reply:
    return Reply(None, "C-1", "listening", "U-1")  # type: ignore[arg-type]


async def opened(session: StubSession) -> StubSession:
    return session


async def test_take_returns_the_open_fork_of_its_reply_once():
    fork, first, session = SessionFork(), reply(), StubSession()
    fork.open(first, lambda: opened(session))
    fork.open(first, lambda: opened(StubSession()))
    await asyncio.sleep(0)
    assert fork.take(first) is session
    assert fork.take(first) is None
    await fork.close()
    assert not session.closed


async def test_a_fork_of_another_reply_is_discarded_and_closed():
    fork, first, session = SessionFork(), reply(), StubSession()
    fork.open(first, lambda: opened(session))
    await asyncio.sleep(0)
    assert fork.take(reply()) is None
    await fork.close()
    assert session.closed


async def test_a_fork_still_opening_is_discarded_and_closed_once_open():
    fork, first, session = SessionFork(), reply(), StubSession()
    release = asyncio.Event()

    async def slow() -> StubSession:
        await release.wait()
        return session

    fork.open(first, slow)
    assert fork.take(first) is None
    release.set()
    await fork.close()
    assert session.closed


async def test_a_fork_that_fails_to_open_is_never_taken():
    fork, first = SessionFork(), reply()

    async def failing() -> StubSession:
        raise ConnectionError("unreachable")

    fork.open(first, failing)
    await asyncio.sleep(0)
    assert fork.take(first) is None
    await fork.close()


async def test_retire_with_keep_transcript_closes_and_leaves_the_transcript():
    fork, session = SessionFork(), StubSession()
    fork.retire(session, keep_transcript=True)  # type: ignore[arg-type]
    await fork.close()
    assert session.closed and session.kept


async def test_retire_closes_a_session_in_the_background():
    fork, session = SessionFork(), StubSession()
    fork.retire(session)  # type: ignore[arg-type]
    await fork.close()
    assert session.closed


async def test_ready_waits_for_the_fork_still_opening_and_returns_it():
    fork, first, session = SessionFork(), reply(), StubSession()
    release = asyncio.Event()

    async def slow() -> StubSession:
        await release.wait()
        return session

    fork.open(first, slow)
    assert fork.opening
    waiting = asyncio.ensure_future(fork.ready(first))
    await asyncio.sleep(0)
    assert not waiting.done()
    release.set()
    assert await waiting is session
    assert not fork.opening
    await fork.close()
    assert not session.closed


async def test_ready_returns_none_when_the_fork_still_opening_fails():
    fork, first = SessionFork(), reply()

    async def failing() -> StubSession:
        await asyncio.sleep(0)
        raise ConnectionError("unreachable")

    fork.open(first, failing)
    assert await fork.ready(first) is None
    assert not fork.opening
    await fork.close()


async def test_ready_of_another_reply_discards_the_fork():
    fork, first, session = SessionFork(), reply(), StubSession()
    fork.open(first, lambda: opened(session))
    assert await fork.ready(reply()) is None
    await fork.close()
    assert session.closed
