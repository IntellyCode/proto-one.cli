import asyncio
import sys
from pathlib import Path

from jarvis.bus import EventBus
from jarvis.contracts.events.mute_toggle_requested import MuteToggleRequested
from jarvis.contracts.events.stop_requested import StopRequested
from jarvis.hotkeys import GlobalKeys

FAKE_HOST = (
    "import sys\n"
    "print('{\"key\": \"interrupt\"}', flush=True)\n"
    "print('{\"key\": \"mute\"}', flush=True)\n"
    "sys.stdin.read()\n"
)


async def test_the_helper_lines_publish_a_hotkey_stop_and_a_mute_toggle(tmp_path: Path):
    bus = EventBus(asyncio.get_running_loop())
    subscription = bus.subscribe(StopRequested, MuteToggleRequested)
    keys = GlobalKeys(bus, [sys.executable, "-c", FAKE_HOST], tmp_path / "hotkeys.log")
    await keys.start()
    events = aiter(subscription)
    first = await asyncio.wait_for(anext(events), 5)
    second = await asyncio.wait_for(anext(events), 5)
    await keys.close()
    assert isinstance(first, StopRequested) and first.source == "hotkey"
    assert isinstance(second, MuteToggleRequested)


def test_the_host_command_names_each_key():
    command = GlobalKeys.host_command({"interrupt": "option+cmd+grave", "mute": "ctrl+cmd+m"})
    assert command[-2:] == ["interrupt=option+cmd+grave", "mute=ctrl+cmd+m"]
