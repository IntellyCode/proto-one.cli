import asyncio

from jarvis.app.app_lifecycle import AppLifecycle
from jarvis.app.app_parts import AppParts
from jarvis.app.shutdown import Shutdown
from jarvis.bus import EventBus
from jarvis.config import JarvisConfig


async def test_close_after_a_failed_start_cancels_the_seed_and_runs_every_shutdown_step(
    config: JarvisConfig,
):
    closed: list[str] = []

    async def close_database():
        closed.append("database")

    parts = AppParts()
    parts.shutdown = Shutdown(EventBus(asyncio.get_running_loop()))
    parts.shutdown.register("database", close_database)
    parts.tasks = [asyncio.create_task(asyncio.Event().wait())]
    parts.dropping = set()
    parts.seeding = asyncio.create_task(asyncio.Event().wait())
    await asyncio.wait_for(AppLifecycle(config, False, parts).close(), 5.0)
    assert parts.seeding.cancelled() and parts.tasks[0].cancelled()
    assert closed == ["database"]
    assert [
        (system, status.status) for system, status in parts.shutdown.systems.items()
    ] == [("background", "closed"), ("database", "closed")]
