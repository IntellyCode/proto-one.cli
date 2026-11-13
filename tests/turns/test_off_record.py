import asyncio

from jarvis.bus import EventBus
from jarvis.contracts import ConversationEnded, OffRecordChanged
from jarvis.turns.off_record import OffRecord
from tests.turns.fakes import RecordingBus


def test_switch_publishes_and_reports_a_change():
    bus = RecordingBus()
    state = OffRecord(bus)
    assert state.on is False
    assert state.switch(True, 5.0) is True
    assert state.on is True
    (event,) = bus.of(OffRecordChanged)
    assert (event.on, event.ts) == (True, 5.0)


def test_switching_to_the_same_state_changes_nothing():
    bus = RecordingBus()
    state = OffRecord(bus)
    assert state.switch(False, 5.0) is False
    assert bus.of(OffRecordChanged) == []


async def test_the_conversation_end_switches_it_off():
    bus = EventBus(asyncio.get_running_loop())
    state = OffRecord(bus)
    state.switch(True, 5.0)
    follower = asyncio.create_task(state.follow())
    await asyncio.sleep(0)
    try:
        bus.publish(
            ConversationEnded(
                ts=9.0, conversation_id="C-1", started_ts=1.0, ended_ts=9.0, n_turns=2
            )
        )
        for _ in range(50):
            if state.on is False:
                break
            await asyncio.sleep(0)
        assert state.on is False
    finally:
        follower.cancel()
