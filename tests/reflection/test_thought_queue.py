import asyncio

from jarvis.bus import EventBus
from jarvis.contracts import ThoughtPassed, ThoughtResolved
from jarvis.reflection.thought_queue import ThoughtQueue
from tests.reflection.fakes import FakeThoughtStore, thought


async def make(wait=None) -> tuple[ThoughtQueue, FakeThoughtStore, EventBus]:
    bus = EventBus(asyncio.get_running_loop())
    store = FakeThoughtStore()
    return ThoughtQueue(store, bus, wait=wait), store, bus


async def test_add_stores_and_publishes_a_second_thought():
    queue, store, bus = await make()
    passed = bus.subscribe(ThoughtPassed)
    second = thought("R-1", "second")
    await queue.add(second)
    await queue.add(thought("R-2", "background"))
    assert store.added[0] == second and len(store.added) == 2
    assert (await anext(aiter(passed))).thought == second
    passed.close()
    assert [event async for event in passed] == []


async def test_take_returns_every_thought_oldest_first_and_publishes_nothing():
    queue, _, bus = await make()
    resolved = bus.subscribe(ThoughtResolved)
    await queue.add(thought("R-1", "second"))
    await queue.add(thought("R-2", "background"))
    await queue.add(thought("R-3", "background", conversation_id="C-2"))
    assert [t.thought_id for t in queue.take("C-1")] == ["R-1", "R-2"]
    assert queue.take("C-1") == []
    resolved.close()
    assert [event async for event in resolved] == []


async def test_put_back_returns_thoughts_to_the_front_and_republishes_a_second():
    queue, _, bus = await make()
    await queue.add(thought("R-1", "second"))
    await queue.add(thought("R-2", "background"))
    taken = queue.take("C-1")
    await queue.add(thought("R-3", "background"))
    passed = bus.subscribe(ThoughtPassed)
    queue.put_back(taken)
    assert [t.thought_id for t in queue.queued] == ["R-1", "R-2", "R-3"]
    assert (await anext(aiter(passed))).thought.thought_id == "R-1"
    passed.close()
    assert [event async for event in passed] == []


async def test_take_second_removes_only_a_queued_second_thought():
    queue, _, _ = await make()
    await queue.add(thought("R-1", "second"))
    await queue.add(thought("R-2", "background"))
    assert queue.take_second("R-2") is None
    assert queue.take_second("R-1").thought_id == "R-1"
    assert queue.take_second("R-1") is None
    assert [t.thought_id for t in queue.take("C-1")] == ["R-2"]


async def test_resolve_writes_the_fate_and_the_voicing_turn():
    queue, store, _ = await make()
    await queue.add(thought("R-1", "second"))
    assert (await queue.resolve("R-1", "voiced", "T-9")).thought_id == "R-1"
    assert await queue.resolve("R-9", "voiced") is None
    assert store.fates == [("R-1", "voiced", "T-9"), ("R-9", "voiced", None)]


async def test_resolve_writes_the_fate_after_expire():
    queue, store, _ = await make()
    await queue.add(thought("R-1", "second"))
    await queue.expire("C-1")
    assert await queue.resolve("R-1", "voiced", "T-9") is None
    assert store.fates == [("R-1", "expired", None), ("R-1", "voiced", "T-9")]


async def test_expire_writes_expired_for_the_queued_thoughts():
    queue, store, _ = await make()
    await queue.add(thought("R-1", "second"))
    await queue.add(thought("R-2", "background"))
    queue.take_second("R-1")
    await queue.expire("C-1")
    assert store.fates == [("R-2", "expired", None)]
    assert queue.queued == []


async def test_an_expired_background_thought_waits_on_the_shelf():
    waits: list[tuple[str, str, str, str | None]] = []

    async def wait(source: str, ref: str, text: str, turn_id: str | None):
        waits.append((source, ref, text, turn_id))

    queue, store, _ = await make(wait)
    text = "The talk is heading to the 2019 paper."
    await queue.add(thought("R-1", "background", text=text))
    await queue.expire("C-1")
    assert waits == [("thought", "R-1", text, "T-1")]
    assert store.fates == [("R-1", "expired", None)]


async def test_an_expired_background_thought_passes_its_turn():
    waits: list[tuple[str, str, str, str | None]] = []

    async def wait(source: str, ref: str, text: str, turn_id: str | None):
        waits.append((source, ref, text, turn_id))

    queue, _, _ = await make(wait)
    expired = thought("R-1", "background")
    await queue.add(expired)
    await queue.expire("C-1")
    assert waits == [("thought", "R-1", expired.text, "T-1")]


async def test_an_expired_second_thought_stays_off_the_shelf():
    waits: list[tuple[str, str, str, str | None]] = []

    async def wait(source: str, ref: str, text: str, turn_id: str | None):
        waits.append((source, ref, text, turn_id))

    queue, _, _ = await make(wait)
    await queue.add(thought("R-1", "second"))
    await queue.expire("C-1")
    assert waits == []
