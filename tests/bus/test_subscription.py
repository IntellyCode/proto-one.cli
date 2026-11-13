import asyncio
import time

from loguru import logger

from jarvis.bus import EventBus
from jarvis.bus.subscription import Subscription
from jarvis.contracts import UserTextSubmitted


def text(i: int) -> UserTextSubmitted:
    return UserTextSubmitted(ts=float(i), text=str(i))


async def test_a_second_close_does_nothing():
    bus = EventBus(asyncio.get_running_loop())
    subscription = bus.subscribe(UserTextSubmitted)
    subscription.close()
    subscription.close()
    bus.publish(text(1))
    assert [event async for event in subscription] == []


async def test_a_full_queue_drops_its_oldest_event():
    subscription = Subscription((UserTextSubmitted,), 2, lambda _: None)
    for i in range(3):
        subscription.put(text(i))
    subscription.close()
    assert [event.text async for event in subscription] == ["1", "2"]


async def test_a_full_queue_warns_once_per_minute(monkeypatch):
    clock = [0.0]
    monkeypatch.setattr(time, "monotonic", lambda: clock[0])
    warnings = []
    sink = logger.add(warnings.append, level="WARNING", format="{message}")
    try:
        subscription = Subscription((UserTextSubmitted,), 1, lambda _: None)
        for i in range(3):
            subscription.put(text(i))
        assert len(warnings) == 1
        clock[0] = 61.0
        for i in range(2):
            subscription.put(text(i))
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
