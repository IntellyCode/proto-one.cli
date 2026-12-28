import asyncio
from contextlib import suppress

from jarvis.contracts import Intention, Notice
from jarvis.intentions.intention_clock import IntentionClock
from jarvis.intentions.intention_store import IntentionStore
from jarvis.memory.database import Database
from tests.contracts.samples import INTENTION
from tests.turns.fakes import VirtualClock

START = 1_000_000.0


class Told:
    """Returns the keys the test marks told."""

    def __init__(self) -> None:
        self.keys: set[str] = set()

    async def __call__(self, keys: list[str]) -> set[str]:
        """Returns the told keys among `keys`."""
        return self.keys & set(keys)


def intention(intention_id: str, **fields) -> Intention:
    """Returns the sample intention with `intention_id` and `fields`."""
    return INTENTION.model_copy(update={"intention_id": intention_id, **fields})


def time_text(ts: float) -> str:
    """Returns `ts` as a plain number."""
    return f"{ts:.0f}"


async def stop(task: asyncio.Task[None]) -> None:
    task.cancel()
    with suppress(asyncio.CancelledError):
        await task


async def test_a_due_reminder_is_published_under_its_id(database: Database):
    store = IntentionStore(database)
    await store.add(intention("I-1", due_ts=START))
    clock = VirtualClock()
    made: list[Notice] = []
    told = Told()
    runner = IntentionClock(store, made.append, time_text, told, clock=clock.now, sleep=clock.sleep)
    task = asyncio.create_task(runner.run())
    try:
        await clock.advance(0)
        notice = made[0]
        assert (notice.key, notice.kind, notice.expires_ts) == ("I-1", "intention", None)
        assert notice.text == "[Status]: a reminder you held is due: ask about the draft"
        assert len(await store.open()) == 1
    finally:
        await stop(task)


async def test_a_told_reminder_closes_as_done(database: Database):
    store = IntentionStore(database)
    await store.add(intention("I-1", due_ts=START))
    clock = VirtualClock()
    made: list[Notice] = []
    told = Told()
    runner = IntentionClock(store, made.append, time_text, told, clock=clock.now, sleep=clock.sleep)
    task = asyncio.create_task(runner.run())
    try:
        await clock.advance(0)
        told.keys.add("I-1")
        await clock.advance(15)
        assert await store.open() == []
        assert len(made) == 1
    finally:
        await stop(task)


async def test_a_reminder_waiting_long_says_its_time(database: Database):
    store = IntentionStore(database)
    await store.add(intention("I-1", due_ts=START))
    clock = VirtualClock()
    made: list[Notice] = []
    told = Told()
    runner = IntentionClock(store, made.append, time_text, told, clock=clock.now, sleep=clock.sleep)
    task = asyncio.create_task(runner.run())
    try:
        await clock.advance(0)
        await clock.advance(1800)
        await clock.advance(15)
        assert made[-1].text == (
            "[Status]: a reminder you held is due: ask about the draft "
            f"(it was due at {time_text(START)})"
        )
        assert len(await store.open()) == 1
    finally:
        await stop(task)


async def test_a_reminder_due_before_the_start_says_so(database: Database):
    store = IntentionStore(database)
    await store.add(intention("I-1", due_ts=START - 60))
    clock = VirtualClock()
    made: list[Notice] = []
    told = Told()
    runner = IntentionClock(store, made.append, time_text, told, clock=clock.now, sleep=clock.sleep)
    task = asyncio.create_task(runner.run())
    try:
        await clock.advance(0)
        assert made[0].text == (
            "[Status]: a reminder you held is due: ask about the draft "
            f"(it was due at {time_text(START - 60)}, before you last started)"
        )
    finally:
        await stop(task)


async def test_a_reminder_set_during_the_run_is_due_on_time(database: Database):
    store = IntentionStore(database)
    await store.add(intention("I-1", due_ts=START + 30.0))
    clock = VirtualClock()
    made: list[Notice] = []
    told = Told()
    runner = IntentionClock(store, made.append, time_text, told, clock=clock.now, sleep=clock.sleep)
    task = asyncio.create_task(runner.run())
    try:
        await clock.advance(0)
        await clock.advance(15)
        await clock.advance(30)
        assert made[0].text == "[Status]: a reminder you held is due: ask about the draft"
    finally:
        await stop(task)


async def test_a_cue_only_intention_is_never_fired_by_the_clock(database: Database):
    store = IntentionStore(database)
    await store.add(intention("I-1", trigger="cue", due_ts=None, cue="the grant comes up"))
    clock = VirtualClock()
    made: list[Notice] = []
    told = Told()
    runner = IntentionClock(store, made.append, time_text, told, clock=clock.now, sleep=clock.sleep)
    task = asyncio.create_task(runner.run())
    try:
        await clock.advance(0)
        await clock.advance(120)
        assert made == []
        assert len(await store.open()) == 1
    finally:
        await stop(task)
