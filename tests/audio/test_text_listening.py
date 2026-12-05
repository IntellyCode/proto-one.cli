

import asyncio

import pytest

from jarvis.audio.text_listening import TextListening


def test_the_text_gate_stays_open_and_records_each_mute_reason_in_order():
    gate = TextListening()
    gate.request_mute("said_for_else")
    gate.request_mute("idle")
    gate.set_owner_muted(True)
    assert gate.requests == ["said_for_else", "idle"]
    assert gate.muted is False
    assert gate.woken_by_name is False


async def test_the_run_stays_pending_until_cancelled():
    task = asyncio.create_task(TextListening().run())
    await asyncio.sleep(0.01)
    assert not task.done()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
