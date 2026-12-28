import asyncio
import sys

from loguru import logger

from jarvis.app.status_publisher import StatusPublisher, peak_resident_bytes
from jarvis.bus import EventBus
from jarvis.contracts import SystemStatusChanged


async def published(
    bus: EventBus, publisher: StatusPublisher, *args: object
) -> list[SystemStatusChanged]:
    subscription = bus.subscribe(SystemStatusChanged)
    publisher.publish(*args)
    subscription.close()
    return [event async for event in subscription]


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
        bus, publisher, "microphone", "failed", "microphone failed to open", 0.5
    )
    assert event.status.system == "microphone"
    assert event.status.status == "failed"
    assert event.status.detail == "microphone failed to open"
    assert event.status.took_s == 0.5
    assert publisher.systems["microphone"] == event.status


def test_the_memory_figure_is_left_out_where_resource_is_missing(monkeypatch):
    monkeypatch.setitem(sys.modules, "resource", None)
    assert peak_resident_bytes() is None


async def test_a_ready_system_logs_no_memory_line_where_resource_is_missing(monkeypatch):
    monkeypatch.setitem(sys.modules, "resource", None)
    monkeypatch.setitem(sys.modules, "mlx.core", None)
    lines: list[str] = []
    handler = logger.add(lambda message: lines.append(message), level="INFO")
    try:
        StatusPublisher(EventBus(asyncio.get_running_loop())).publish("mind", "ready", None, None)
    finally:
        logger.remove(handler)
    assert not any("Memory after" in line for line in lines)
