import asyncio

from jarvis.brain.handover import Handover


async def unused(*args):
    raise AssertionError("no session opens")


async def nothing(*args):
    return None


def handover(**given) -> Handover:
    parts = {
        "handover_at": 10,
        "force_at": 20,
        "carry_verbatim": 100,
        "summarise": unused,
        "open_session": unused,
        "close": unused,
        "prime": nothing,
        "install": nothing,
        "lock": asyncio.Lock(),
        **given,
    }
    return Handover(**parts)


def test_restore_sets_the_summary_and_lines_that_carry_into_the_next_session():
    restored = handover()
    restored.restore("earlier talk", ["[Person] hi", "[Said aloud] hello"])
    assert restored.summary == "earlier talk"
    assert restored.carried() == ["[Person] hi", "[Said aloud] hello"]


async def test_a_close_error_leaves_the_new_session_live():
    closed = []

    async def summarise(summary, lines, job_id):
        return "summary"

    async def open_session(summary, carried):
        return "new", "J-2", None

    async def close(session):
        closed.append(session)
        if session == "old":
            raise RuntimeError("close failed")

    live = handover(
        handover_at=1,
        force_at=1,
        carry_verbatim=1,
        summarise=summarise,
        open_session=open_session,
        close=close,
    )
    live.attach("old", "J-1")
    live.lines.append("Alex: hello")
    assert await live.now()
    assert (live.session, live.job_id) == ("new", "J-2")
    assert closed == ["old"]
