import asyncio

from jarvis.app.reload_trigger import ReloadTrigger


class Rig:
    """The trigger over a fake UI event."""

    def __init__(self):
        self.ui = asyncio.Event()
        self.trigger = ReloadTrigger(self.ui.wait, self.clear)

    def clear(self):
        """Clears the fake UI's event."""
        self.ui.clear()


async def test_the_ui_request_ends_wait():
    rig = Rig()
    run = asyncio.create_task(rig.trigger.wait())
    rig.ui.set()
    await asyncio.wait_for(run, 1.0)


async def test_the_tool_request_ends_wait():
    rig = Rig()
    rig.trigger.request(None)
    await asyncio.wait_for(rig.trigger.wait(), 1.0)


async def test_the_request_keeps_its_turn_until_clear():
    rig = Rig()
    rig.trigger.request("T-1")
    assert rig.trigger.requester_turn_id == "T-1"
    rig.trigger.clear()
    assert rig.trigger.requester_turn_id is None
