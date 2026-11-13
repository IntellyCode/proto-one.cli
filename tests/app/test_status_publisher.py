import asyncio

from jarvis.app.status_publisher import StatusPublisher
from jarvis.bus import EventBus
from jarvis.contracts import SystemStatusChanged


async def published(
    bus: EventBus, publisher: StatusPublisher, *args: object
) -> list[SystemStatusChanged]:
    subscription = bus.subscribe(SystemStatusChanged)
    publisher.publish(*args)
    subscription.close()
    return [event async for event in subscription]


async def test_a_waiting_phase_publishes_no_detail_and_no_time():
    bus = EventBus(asyncio.get_running_loop())
    publisher = StatusPublisher(bus)
    [event] = await published(bus, publisher, "mind", "waiting", None, None)
    assert (event.status.system, event.status.status) == ("mind", "waiting")
    assert event.status.detail is None
    assert event.status.took_s is None


async def test_a_phase_with_a_time_publishes_the_time():
    bus = EventBus(asyncio.get_running_loop())
    publisher = StatusPublisher(bus)
    [event] = await published(bus, publisher, "database", "ready", None, 0.25)
    assert event.status.status == "ready"
    assert event.status.detail is None
    assert event.status.took_s == 0.25
    assert publisher.systems["database"] == event.status


async def test_a_failed_phase_publishes_its_detail_and_time():
    bus = EventBus(asyncio.get_running_loop())
    publisher = StatusPublisher(bus)
    [event] = await published(
        bus, publisher, "vision", "failed", "camera failed to open", 0.5
    )
    assert event.status.system == "vision"
    assert event.status.status == "failed"
    assert event.status.detail == "camera failed to open"
    assert event.status.took_s == 0.5
    assert publisher.systems["vision"] == event.status
