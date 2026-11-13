import asyncio
import time

import pytest
from loguru import logger

from jarvis.bus import EventBus
from jarvis.bus.subscription import Subscription
from jarvis.contracts import UserTextSubmitted, VadFrame
from tests.fakes.held_events import take_held


def text(i: int) -> UserTextSubmitted:
    return UserTextSubmitted(ts=float(i), text=str(i))


def vad(i: int) -> VadFrame:
    return VadFrame(ts=float(i), prob=0.5, rms=0.01, muted=False)


def capture_warnings() -> tuple[list, int]:
    warnings = []
    return warnings, logger.add(warnings.append, level="WARNING", format="{message}")


async def test_a_second_close_does_nothing():
    bus = EventBus(asyncio.get_running_loop())
    subscription = bus.subscribe(UserTextSubmitted)
    subscription.close()
    subscription.close()
    bus.publish(text(1))
    assert [event async for event in subscription] == []


async def test_a_full_queue_drops_its_oldest_event():
    subscription = Subscription((VadFrame,), 2, lambda _: None)
    for i in range(3):
        subscription.put(vad(i))
    subscription.close()
    assert [event.ts async for event in subscription] == [1.0, 2.0]


async def test_a_full_queue_warns_once_per_minute(monkeypatch):
    clock = [0.0]
    monkeypatch.setattr(time, "monotonic", lambda: clock[0])
    warnings = []
    sink = logger.add(warnings.append, level="WARNING", format="{message}")
    try:
        subscription = Subscription((VadFrame,), 1, lambda _: None)
        for i in range(3):
            subscription.put(vad(i))
        assert len(warnings) == 1
        clock[0] = 61.0
        for i in range(2):
            subscription.put(vad(i))
        assert len(warnings) == 2
    finally:
        logger.remove(sink)


def test_closing_detaches_from_the_bus():
    detached = []
    subscription = Subscription((UserTextSubmitted,), 8, detached.append)
    subscription.close()
    assert detached == [subscription]


async def test_iteration_ends_after_the_queued_events_are_consumed():
    subscription = Subscription((UserTextSubmitted,), 8, lambda _: None)
    subscription.put(text(0))
    subscription.put(text(1))
    subscription.close()
    assert [event.text async for event in subscription] == ["0", "1"]


async def test_a_full_queue_keeps_every_control_event():
    warnings, sink = capture_warnings()
    try:
        subscription = Subscription((UserTextSubmitted,), 2, lambda _: None)
        for i in range(5):
            subscription.put(text(i))
    finally:
        logger.remove(sink)
    subscription.close()
    assert [event.text async for event in subscription] == ["0", "1", "2", "3", "4"]
    assert [str(w).strip() for w in warnings] == [
        "Subscription to UserTextSubmitted holds 1 events past its bound of 2"
    ]


async def test_a_full_queue_drops_the_oldest_telemetry_first():
    subscription = Subscription((VadFrame, UserTextSubmitted), 3, lambda _: None)
    for event in (vad(1), text(10), vad(2), text(11)):
        subscription.put(event)
    subscription.close()
    assert [type(e).__name__ + str(e.ts) async for e in subscription] == [
        "UserTextSubmitted10.0",
        "VadFrame2.0",
        "UserTextSubmitted11.0",
    ]


async def test_telemetry_meeting_a_queue_of_control_events_is_dropped():
    warnings, sink = capture_warnings()
    try:
        subscription = Subscription((VadFrame, UserTextSubmitted), 2, lambda _: None)
        for event in (text(0), text(1), vad(2)):
            subscription.put(event)
    finally:
        logger.remove(sink)
    subscription.close()
    assert [event.text async for event in subscription] == ["0", "1"]
    assert [str(w).strip() for w in warnings] == [
        "Subscription to VadFrame, UserTextSubmitted is full; dropping oldest events"
    ]


async def test_take_held_returns_the_held_events_and_empties_the_store():
    subscription = Subscription((VadFrame, UserTextSubmitted), 2, lambda _: None)
    for event in (vad(0), text(1)):
        subscription.put(event)
    assert take_held(subscription) == [vad(0), text(1)]
    assert take_held(subscription) == []
    subscription.put(vad(5))
    assert take_held(subscription) == [vad(5)]
    for event in (text(2), text(3), vad(4)):
        subscription.put(event)
    subscription.close()
    assert [event.ts async for event in subscription] == [2.0, 3.0]


async def test_a_waiting_consumer_wakes_on_put_and_on_close():
    subscription = Subscription((UserTextSubmitted,), 2, lambda _: None)
    events = subscription.__aiter__()
    pending = asyncio.ensure_future(anext(events))
    await asyncio.sleep(0)
    assert not pending.done()
    subscription.put(text(0))
    assert (await asyncio.wait_for(pending, 1.0)).text == "0"
    pending = asyncio.ensure_future(anext(events))
    await asyncio.sleep(0)
    subscription.close()
    with pytest.raises(StopAsyncIteration):
        await asyncio.wait_for(pending, 1.0)
