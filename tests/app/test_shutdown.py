import asyncio

from jarvis.app.shutdown import Shutdown
from jarvis.bus import EventBus
from jarvis.contracts import SystemStatusChanged


async def test_steps_run_last_registered_first_and_a_failing_step_leaves_the_rest_running():
    bus = EventBus(asyncio.get_running_loop())
    shutdown = Shutdown(bus)
    closed: list[str] = []

    async def mind():
        raise RuntimeError("close failed")

    shutdown.register("database", lambda: closed.append("database"))
    shutdown.register("mind", mind)
    shutdown.register("microphone", lambda: closed.append("microphone"))
    subscription = bus.subscribe(SystemStatusChanged)
    await shutdown.run()
    subscription.close()
    reported = [event.status async for event in subscription]
    assert closed == ["microphone", "database"]
    assert [(status.system, status.status) for status in reported] == [
        ("microphone", "closing"),
        ("microphone", "closed"),
        ("mind", "closing"),
        ("mind", "failed"),
        ("database", "closing"),
        ("database", "closed"),
    ]
    assert reported[3].detail == "close failed"
