import asyncio

from jarvis.app.shutdown_trigger import ShutdownTrigger


async def test_run_returns_once_requested_and_idle():
    reads = 0

    def idle() -> bool:
        nonlocal reads
        reads += 1
        return reads == 3

    trigger = ShutdownTrigger(poll_s=0)
    async with asyncio.timeout(1.0):
        run = asyncio.create_task(trigger.run(idle))
        trigger.request()
        await run
    assert reads == 3


async def test_run_waits_for_the_request():
    trigger = ShutdownTrigger(poll_s=0)
    run = asyncio.create_task(trigger.run(lambda: True))
    for _ in range(5):
        await asyncio.sleep(0)
    assert not run.done()
    run.cancel()
    await asyncio.gather(run, return_exceptions=True)
