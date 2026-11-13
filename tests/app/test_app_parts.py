import asyncio

import pytest

from jarvis.app.app_parts import AppParts
from jarvis.bus import EventBus


async def test_a_set_part_reads_back_and_an_unset_part_raises_attribute_error():
    parts = AppParts()
    bus = EventBus(asyncio.get_running_loop())
    parts.bus = bus
    assert parts.bus is bus
    with pytest.raises(AttributeError, match="brain"):
        _ = parts.brain
