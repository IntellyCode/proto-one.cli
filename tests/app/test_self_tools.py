import asyncio

from jarvis.app.reload_trigger import ReloadTrigger
from jarvis.app.reload_watch import ReloadWatch
from jarvis.app.self_tools import SelfTools


async def test_reload_requests_and_returns_the_line():
    ui = asyncio.Event()
    trigger = ReloadTrigger(ui.wait, ui.clear)
    tools = SelfTools(trigger)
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
        definition for definition in SelfTools(trigger).tools if definition.name == "reload"
    )
    await definition.handler({})
    await asyncio.wait_for(watch, 1.0)
    assert checks == [1]
