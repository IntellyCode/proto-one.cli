import asyncio
from collections.abc import Awaitable, Callable

import pytest
from pydantic import ValidationError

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


async def test_declared_systems_are_waiting_before_any_step_runs():
    bus = EventBus(asyncio.get_running_loop())
    startup = Startup(bus, Shutdown(bus))
    startup.declare("mind", "reflection", "microphone")
    assert {name: s.status for name, s in startup.systems.items()} == {
        "mind": "waiting",
        "reflection": "waiting",
        "microphone": "waiting",
    }


async def test_a_step_returning_none_publishes_ready():
    bus = EventBus(asyncio.get_running_loop())
    startup = Startup(bus, Shutdown(bus))
    startup.register("database", lambda: None)
    reported = await statuses(bus, startup.run)
    assert [(s.status, s.detail) for s in reported] == [("loading", None), ("ready", None)]


async def test_only_none_from_a_step_publishes_ready():
    bus = EventBus(asyncio.get_running_loop())
    startup = Startup(bus, Shutdown(bus))
    startup.register("database", lambda: "")
    with pytest.raises(ValidationError):
        await startup.run()


async def test_a_step_returning_a_phase_publishes_that_phase():
    bus = EventBus(asyncio.get_running_loop())
    startup = Startup(bus, Shutdown(bus))
    startup.register("mind", lambda: "usage_paused")
    reported = await statuses(bus, startup.run)
    assert [(s.status, s.detail) for s in reported] == [
        ("loading", None),
        ("usage_paused", None),
    ]


async def test_a_step_returning_a_phase_and_a_detail_publishes_both():
    bus = EventBus(asyncio.get_running_loop())
    startup = Startup(bus, Shutdown(bus))
    startup.register("speaker_embedder", lambda: ("failed", "model file absent"))
    reported = await statuses(bus, startup.run)
    assert [(s.status, s.detail) for s in reported] == [
        ("loading", None),
        ("failed", "model file absent"),
    ]


async def test_a_failing_step_lets_its_round_finish_and_every_begun_close_runs():
    bus = EventBus(asyncio.get_running_loop())
    shutdown = Shutdown(bus)
    startup = Startup(bus, shutdown)
    closed: list[str] = []

    async def camera():
        raise RuntimeError("camera failed to open")

    startup.register("database", lambda: None, lambda: closed.append("database"))
    startup.register("vision", camera, lambda: closed.append("vision"))
    startup.register("mind", lambda: None, lambda: closed.append("mind"))

    async def run():
        with pytest.raises(RuntimeError, match="camera failed"):
            await startup.run()

    reported = await statuses(bus, run)
    assert [(s.system, s.detail) for s in reported if s.status == "failed"] == [
        ("vision", "camera failed to open")
    ]
    await shutdown.run()
    assert closed == ["mind", "vision", "database"]
