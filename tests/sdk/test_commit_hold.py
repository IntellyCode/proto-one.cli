import asyncio

from jarvis.sdk.commit_hold import DENIED, CommitHold


def call(name: str = "mcp__jarvis__note", **extra) -> dict:
    return {"tool_name": name, "tool_input": {}, **extra}


async def test_an_open_hold_passes_every_call_at_once():
    assert await CommitHold()(call(), "t-1", None) == {}


async def test_an_armed_call_waits_for_the_release_and_then_passes():
    hold = CommitHold()
    hold.arm()
    waiting = asyncio.create_task(hold(call(), "t-1", None))
    await asyncio.sleep(0.01)
    assert not waiting.done()
    hold.release()
    assert await asyncio.wait_for(waiting, 1.0) == {}
    assert hold.state == "open"


async def test_a_cancel_denies_the_waiting_call_and_the_calls_until_the_next_arm():
    hold = CommitHold()
    hold.arm()
    waiting = asyncio.create_task(hold(call(), "t-1", None))
    await asyncio.sleep(0.01)
    hold.cancel()
    assert await asyncio.wait_for(waiting, 1.0) == DENIED
    assert await hold(call(), "t-2", None) == DENIED
    hold.arm()
    again = asyncio.create_task(hold(call(), "t-3", None))
    await asyncio.sleep(0.01)
    assert not again.done()
    hold.release()
    assert await again == {}


async def test_a_call_denied_by_a_cancel_stays_denied_when_the_hold_arms_before_it_wakes():
    hold = CommitHold()
    hold.arm()
    waiting = asyncio.create_task(hold(call(), "t-1", None))
    await asyncio.sleep(0.01)
    hold.cancel()
    hold.arm()
    assert await asyncio.wait_for(waiting, 1.0) == DENIED


async def test_subagent_calls_and_schema_searches_pass_an_armed_hold():
    hold = CommitHold()
    hold.arm()
    assert await hold(call("Bash", agent_id="a-1"), "t-1", None) == {}
    assert await hold(call("ToolSearch"), "t-2", None) == {}
