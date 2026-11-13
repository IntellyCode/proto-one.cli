import asyncio

from jarvis.app.reload_trigger import ReloadTrigger


class Rig:
    """The trigger over a fake UI event that records its clears."""

    def __init__(self):
        self.ui = asyncio.Event()
        self.cleared = 0
        self.trigger = ReloadTrigger(self.ui.wait, self.clear)

    def clear(self):
        """Clears the fake UI's event and counts the clear."""
        self.cleared += 1
        self.ui.clear()


async def test_the_ui_request_ends_wait():
    rig = Rig()
    run = asyncio.create_task(rig.trigger.wait())
    rig.ui.set()
    await asyncio.wait_for(run, 1.0)


async def test_the_tool_request_ends_wait():
    rig = Rig()
    rig.trigger.request()
    await asyncio.wait_for(rig.trigger.wait(), 1.0)


async def test_clear_clears_both():
    rig = Rig()
    rig.ui.set()
    rig.trigger.request()
    rig.trigger.clear()
    assert (rig.cleared, rig.ui.is_set(), rig.trigger._requested.is_set()) == (1, False, False)
