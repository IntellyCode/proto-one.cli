import asyncio

from jarvis.app.reload_trigger import ReloadTrigger
from jarvis.app.reload_watch import ReloadWatch
from jarvis.app.self_tools import SelfTools
from jarvis.app.shutdown_trigger import ShutdownTrigger
from tests.fakes.served import served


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
        for definition in served(
            SelfTools(trigger, ShutdownTrigger(), lambda: "T-9", lambda: None).tools
        )
        if definition.name == "reload"
    )
    await definition.handler({})
    await asyncio.wait_for(watch, 1.0)
    assert checks == [1]
    assert trigger.requester_turn_id == "T-9"


async def test_shut_down_requests_a_shutdown():
    ui = asyncio.Event()
    trigger = ReloadTrigger(ui.wait, ui.clear)
    shutdown = ShutdownTrigger(poll_s=0)
    definition = next(
        definition
        for definition in served(SelfTools(trigger, shutdown, lambda: None, lambda: None).tools)
        if definition.name == "shut_down"
    )
    assert definition.input_schema == {"type": "object", "properties": {}}
    result = await definition.handler({})
    assert result["content"][0]["text"] == "Closing once this reply has been spoken."
    await asyncio.wait_for(shutdown.run(lambda: True), 1.0)


async def test_the_chime_tool_rings_the_chime():
    rung: list[int] = []
    ui = asyncio.Event()
    tools = SelfTools(
        ReloadTrigger(ui.wait, ui.clear), ShutdownTrigger(), lambda: None, lambda: rung.append(1)
    )
    definition = next(
        definition for definition in served(tools.tools) if definition.name == "chime"
    )
    result = await definition.handler({})
    assert result["content"][0]["text"] == "The chime plays."
    assert rung == [1]
