import asyncio
import threading
from collections.abc import Awaitable, Callable

import pytest

from jarvis.app.shutdown import Shutdown
from jarvis.app.startup import Startup
from jarvis.bus import EventBus
from jarvis.contracts import SystemStatus, SystemStatusChanged


async def statuses(bus: EventBus, run: Callable[[], Awaitable[None]]) -> list[SystemStatus]:
    subscription = bus.subscribe(SystemStatusChanged)
    try:
        await run()
    finally:
        subscription.close()
    return [event.status async for event in subscription]


async def test_loads_run_in_order_and_the_open_steps_wait_for_the_mind():
    bus = EventBus(asyncio.get_running_loop())
    startup = Startup(bus, Shutdown(bus))
    order: list[str] = []

    async def mind():
        order.append("mind")
        return "usage_paused"

    startup.register("database", lambda: order.append("database"))
    startup.register_open("input", lambda: order.append("input"))
    await startup.run()
    assert order == ["database"]
    startup.register("mind", mind)
    startup.register("reflection", lambda: order.append("reflection"))
    reported = await statuses(bus, startup.run)
    assert order == ["database", "mind", "reflection", "input"]
    assert [(status.system, status.status) for status in reported] == [
        ("mind", "loading"),
        ("mind", "usage_paused"),
        ("reflection", "loading"),
        ("reflection", "ready"),
        ("input", "loading"),
        ("input", "ready"),
    ]
    assert all(status.took_s is not None for status in reported[1::2])


async def test_a_step_returning_none_publishes_ready():
    bus = EventBus(asyncio.get_running_loop())
    startup = Startup(bus, Shutdown(bus))
    startup.register("database", lambda: None)
    reported = await statuses(bus, startup.run)
    assert [(s.status, s.detail) for s in reported] == [("loading", None), ("ready", None)]


async def test_a_step_returning_a_phase_publishes_that_phase():
    bus = EventBus(asyncio.get_running_loop())
    startup = Startup(bus, Shutdown(bus))
    startup.register("mind", lambda: "usage_paused")
    reported = await statuses(bus, startup.run)
    assert [(s.status, s.detail) for s in reported] == [
        ("loading", None),
        ("usage_paused", None),
    ]


async def test_a_failing_step_lets_its_round_finish_and_every_begun_close_runs():
    bus = EventBus(asyncio.get_running_loop())
    shutdown = Shutdown(bus)
    startup = Startup(bus, shutdown)
    closed: list[str] = []

    async def microphone():
        raise RuntimeError("microphone failed to open")

    startup.register("database", lambda: None, lambda: closed.append("database"))
    startup.register("microphone", microphone, lambda: closed.append("microphone"))
    startup.register("mind", lambda: None, lambda: closed.append("mind"))

    async def run():
        with pytest.raises(RuntimeError, match="microphone failed"):
            await startup.run()

    reported = await statuses(bus, run)
    assert [(s.system, s.detail) for s in reported if s.status == "failed"] == [
        ("microphone", "microphone failed to open")
    ]
    await shutdown.run()
    assert closed == ["mind", "microphone", "database"]


async def test_fail_from_a_thread_publishes_failed_with_the_detail():
    bus = EventBus(asyncio.get_running_loop())
    startup = Startup(bus, Shutdown(bus))
    subscription = bus.subscribe(SystemStatusChanged)
    thread = threading.Thread(target=startup.fail, args=("hotkeys", "hot-key helper stopped"))
    thread.start()
    thread.join()
    event = await asyncio.wait_for(anext(aiter(subscription)), 5)
    assert (event.status.system, event.status.status, event.status.detail) == (
        "hotkeys",
        "failed",
        "hot-key helper stopped",
    )
    assert startup.systems["hotkeys"].status == "failed"
