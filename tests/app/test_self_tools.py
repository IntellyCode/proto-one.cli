import asyncio

from jarvis.app.reload_trigger import ReloadTrigger
from jarvis.app.reload_watch import ReloadWatch
from jarvis.app.self_tools import SelfTools
from jarvis.app.shutdown_trigger import ShutdownTrigger


async def owner() -> bool:
    return True


async def guest() -> bool:
    return False


async def test_reload_requests_and_returns_the_line():
    ui = asyncio.Event()
    trigger = ReloadTrigger(ui.wait, ui.clear)
    tools = SelfTools(trigger, ShutdownTrigger(), owner)
    assert tools.tools[0] is not tools.tools[0]
    definition = next(definition for definition in tools.tools if definition.name == "reload")
    assert definition.input_schema == {"type": "object", "properties": {}}
    assert definition.description.startswith("Restarts you with your newest code")
    result = await definition.handler({})
    assert result["content"][0]["text"] == "Reloading once the room is quiet."
    await asyncio.wait_for(trigger.wait(), 1.0)


async def test_the_reload_tool_ends_the_reload_watch():
    ui = asyncio.Event()
    trigger = ReloadTrigger(ui.wait, ui.clear)
    checks: list[int] = []

    async def check() -> None:
        checks.append(1)

    watch = asyncio.create_task(
        ReloadWatch(
            trigger.wait, lambda: True, check, lambda line: None, trigger.clear, poll_s=0.01
        ).run()
    )
    definition = next(
        definition
        for definition in SelfTools(trigger, ShutdownTrigger(), owner).tools
        if definition.name == "reload"
    )
    await definition.handler({})
    await asyncio.wait_for(watch, 1.0)
    assert checks == [1]


async def test_shut_down_from_the_owner_requests_a_shutdown():
    ui = asyncio.Event()
    trigger = ReloadTrigger(ui.wait, ui.clear)
    shutdown = ShutdownTrigger(poll_s=0)
    definition = next(
        definition
        for definition in SelfTools(trigger, shutdown, owner).tools
        if definition.name == "shut_down"
    )
    assert definition.input_schema == {"type": "object", "properties": {}}
    result = await definition.handler({})
    assert result["content"][0]["text"] == "Closing once this reply has been spoken."
    await asyncio.wait_for(shutdown.run(lambda: True), 1.0)


async def test_shut_down_from_another_voice_leaves_jarvis_running():
    ui = asyncio.Event()
    trigger = ReloadTrigger(ui.wait, ui.clear)
    shutdown = ShutdownTrigger(poll_s=0)
    definition = next(
        definition
        for definition in SelfTools(trigger, shutdown, guest).tools
        if definition.name == "shut_down"
    )
    result = await definition.handler({})
    assert result["content"][0]["text"] == (
        "Closing Jarvis follows the owner's own request; this one came from another voice."
    )
    run = asyncio.create_task(shutdown.run(lambda: True))
    for _ in range(5):
        await asyncio.sleep(0)
    assert not run.done()
    run.cancel()
    await asyncio.gather(run, return_exceptions=True)
