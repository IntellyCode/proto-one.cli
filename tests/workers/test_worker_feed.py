import asyncio

import pytest

from jarvis.bus import EventBus
from jarvis.contracts import WorkerStream
from jarvis.workers.worker_feed import WorkerFeed


@pytest.fixture
async def bus() -> EventBus:
    return EventBus(asyncio.get_running_loop())


async def test_add_numbers_entries_per_task_and_publishes(bus):
    feed = WorkerFeed(bus, 10, clock=lambda: 100.0)
    events = aiter(bus.subscribe(WorkerStream))
    first = feed.add("K-1", "Core 1", "call", "Read /notes/a.md")
    second = feed.add("K-1", "Core 1", "text", "I read the notes.")
    other = feed.add("K-2", None, "prompt", "brief")
    received = [await anext(events) for _ in range(3)]
    assert [first.seq, second.seq, other.seq] == [1, 2, 1]
    assert received == [first, second, other]


async def test_the_ring_keeps_the_latest_entries(bus):
    feed = WorkerFeed(bus, 3, clock=lambda: 100.0)
    for index in range(5):
        feed.add("K-1", "Core 1", "text", f"line {index}")
    assert [entry.seq for entry in feed.entries("K-1")] == [3, 4, 5]
    sixth = feed.add("K-1", "Core 1", "text", "line 5")
    assert sixth.seq == 6


async def test_entries_of_an_unknown_task_are_empty(bus):
    feed = WorkerFeed(bus, 3, clock=lambda: 100.0)
    assert feed.entries("K-9") == []
