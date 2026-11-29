import asyncio

import pytest

from jarvis.bus import EventBus
from jarvis.contracts import ConversationEnded, ConversationStarted, SessionHandedOver
from jarvis.turns.conversation_clock import ConversationClock
from tests.turns.fakes import FakeConversationStore, FakeTurnLog, VirtualClock, settle, turn


@pytest.fixture
async def rig():
    time = VirtualClock()
    bus = EventBus(asyncio.get_running_loop())
    subscription = bus.subscribe(ConversationStarted, ConversationEnded)
    events = []

    async def collect():
        async for event in subscription:
            events.append(event)

    store, turns = FakeConversationStore(), FakeTurnLog()
    clock = ConversationClock(bus, store, turns, time.now)
    tasks = [asyncio.create_task(clock.run()), asyncio.create_task(collect())]
    await settle()
    yield clock, time, store, turns, events, bus
    for task in tasks:
        task.cancel()


async def test_first_touch_opens_one_conversation(rig):
    clock, time, store, _, events, _ = rig
    first = await clock.touch(time.now())
    second = await clock.touch(time.now() + 1)
    await settle()
    assert first == second == clock.conversation_id
    assert store.opened == [(first, time.now())]
    assert [type(e) for e in events] == [ConversationStarted]


async def test_a_conversation_stays_open_through_an_idle_hour(rig):
    clock, time, _, _, events, _ = rig
    conversation_id = await clock.touch(time.now())
    await time.advance(3600)
    assert clock.conversation_id == conversation_id
    assert [type(e) for e in events] == [ConversationStarted]


async def test_a_handover_ends_the_conversation_and_the_next_touch_opens_another(rig):
    clock, time, store, turns, events, bus = rig
    started = time.now()
    conversation_id = await clock.touch(started)
    await time.advance(300)
    await clock.touch(time.now())
    turns.records = [turn(conversation_id)] * 3
    bus.publish(SessionHandedOver(ts=time.now()))
    await settle()
    (ended,) = [e for e in events if isinstance(e, ConversationEnded)]
    assert (ended.conversation_id, ended.started_ts, ended.ended_ts, ended.n_turns) == (
        conversation_id,
        started,
        started + 300,
        3,
    )
    assert store.closed == [(conversation_id, started + 300, 3)]
    assert clock.conversation_id is None
    next_id = await clock.touch(time.now())
    await settle()
    assert next_id != conversation_id
    assert [type(e) for e in events] == [
        ConversationStarted,
        ConversationEnded,
        ConversationStarted,
    ]


async def test_resume_continues_the_stored_conversation_and_a_handover_ends_it(rig):
    clock, time, store, turns, events, bus = rig
    last = time.now() - 100
    clock.resume("C-kept", last - 50, last)
    await settle()
    assert (clock.conversation_id, clock.started_ts, clock.last_ts) == ("C-kept", last - 50, last)
    assert [(type(e), e.conversation_id) for e in events] == [(ConversationStarted, "C-kept")]
    assert store.opened == []
    assert await clock.touch(time.now()) == "C-kept"
    bus.publish(SessionHandedOver(ts=time.now()))
    await settle()
    assert [type(e) for e in events] == [ConversationStarted, ConversationEnded]
    assert clock.conversation_id is None
