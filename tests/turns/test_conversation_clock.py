import asyncio
from pathlib import Path

import pytest

from jarvis.bus import EventBus
from jarvis.config import JarvisConfig
from jarvis.contracts import ConversationEnded, ConversationStarted
from jarvis.turns.conversation_clock import ConversationClock
from tests.turns.fakes import FakeConversationStore, FakeTurnLog, VirtualClock, settle, turn

CONFIG = JarvisConfig.load(Path(__file__).parents[2] / "config" / "jarvis.yaml").turns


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
    clock = ConversationClock(CONFIG, bus, store, turns, time.now, time.sleep)
    tasks = [asyncio.create_task(clock.run()), asyncio.create_task(collect())]
    yield clock, time, store, turns, events
    for task in tasks:
        task.cancel()


async def test_first_touch_opens_one_conversation(rig):
    clock, time, store, _, events = rig
    first = await clock.touch(time.now())
    second = await clock.touch(time.now() + 1)
    await settle()
    assert first == second == clock.conversation_id
    assert store.opened == [(first, time.now())]
    assert [type(e) for e in events] == [ConversationStarted]


async def test_ends_conversation_idle_s_after_the_last_touch(rig):
    clock, time, store, turns, events = rig
    started = time.now()
    conversation_id = await clock.touch(started)
    await time.advance(300)
    await clock.touch(time.now())
    turns.records = [turn(conversation_id)] * 3
    await time.advance(599)
    assert clock.conversation_id == conversation_id
    await time.advance(2)
    (ended,) = [e for e in events if isinstance(e, ConversationEnded)]
    assert (ended.conversation_id, ended.started_ts, ended.ended_ts, ended.n_turns) == (
        conversation_id,
        started,
        started + 300,
        3,
    )
    assert store.closed == [(conversation_id, started + 300, 3)]
    assert clock.conversation_id is None
    assert await clock.touch(time.now()) != conversation_id


async def test_resume_continues_the_stored_conversation_and_ends_it_idle_s_after_its_last_touch(
    rig,
):
    clock, time, store, turns, events = rig
    last = time.now() - 100
    clock.resume("C-kept", last - 50, last)
    await settle()
    assert (clock.conversation_id, clock.started_ts, clock.last_ts) == ("C-kept", last - 50, last)
    assert [(type(e), e.conversation_id) for e in events] == [(ConversationStarted, "C-kept")]
    assert store.opened == []
    assert await clock.touch(time.now()) == "C-kept"
    await time.advance(599)
    assert clock.conversation_id == "C-kept"
    await time.advance(2)
    assert [type(e) for e in events] == [ConversationStarted, ConversationEnded]
    assert clock.conversation_id is None


async def test_end_between_conversations_does_nothing(rig):
    clock, _, store, _, events = rig
    await clock.end()
    await settle()
    assert store.closed == []
    assert events == []
