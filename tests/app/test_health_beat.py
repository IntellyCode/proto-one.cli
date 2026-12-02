import asyncio
from types import SimpleNamespace

from loguru import logger

from jarvis.app.health_beat import HealthBeat
from jarvis.bus import EventBus
from jarvis.contracts import ExchangeRecorded, SystemStatus, SystemStatusChanged


async def test_a_beat_logs_the_counts_and_the_phases_it_has_seen():
    lines: list[str] = []
    sink = logger.add(lambda message: lines.append(message.record["message"]), level="INFO")
    bus = EventBus(asyncio.get_running_loop())
    beat = HealthBeat(bus, SimpleNamespace(available=True), "pocket_tts", minutes=1)
    beat._seconds = 0.01
    bus.publish(ExchangeRecorded(ts=1.0, conversation_id="C-1", turn_id="T-1", lines=[]))
    bus.publish(
        SystemStatusChanged(
            ts=1.0,
            status=SystemStatus(system="mind", status="ready", detail=None, took_s=None),
        )
    )
    task = asyncio.create_task(beat.run())
    await asyncio.sleep(0.1)
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    logger.remove(sink)
    [health, *_] = [line for line in lines if line.startswith("Health:")]
    assert " replies=1 " in health
    assert " mind=ready " in health
    assert " voice=none " in health
    assert " usage=available" in health
