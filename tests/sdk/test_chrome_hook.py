import asyncio

from jarvis.sdk.chrome_hook import ChromeHook
from jarvis.sdk.commit_gate_hook import CommitGateHook

REASON = "Chrome is still opening; try the browser again in a moment."


def fake_ready(answer: bool):
    """Returns an async `ready` answering `answer` and the list of its calls."""
    calls: list[bool] = []

    async def ready() -> bool:
        calls.append(answer)
        return answer

    return ready, calls


def call() -> dict:
    return {
        "hook_event_name": "PreToolUse",
        "tool_name": "mcp__claude-in-chrome__navigate",
        "tool_input": {"url": "https://example.com"},
    }


async def test_a_ready_chrome_passes_the_call():
    ready, calls = fake_ready(True)
    hook = ChromeHook(ready)
    assert await hook(call(), None, None) == {}
    assert calls == [True]


async def test_chrome_still_opening_denies_the_call_with_the_reason():
    ready, _ = fake_ready(False)
    hook = ChromeHook(ready)
    output = await hook(call(), None, None)
    assert output == {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": REASON,
        }
    }


async def test_a_held_gate_keeps_chrome_closed_until_the_commit():
    ready, calls = fake_ready(True)
    verdict: asyncio.Future[bool] = asyncio.get_running_loop().create_future()

    async def wait(tool_use_id) -> bool:
        return await verdict

    pending = asyncio.create_task(ChromeHook(ready, CommitGateHook(wait))(call(), None, None))
    await asyncio.sleep(0.05)
    assert calls == [] and not pending.done()
    verdict.set_result(True)
    assert await pending == {}
    assert calls == [True]


async def test_a_gate_that_denies_never_opens_chrome():
    ready, calls = fake_ready(True)

    async def wait(tool_use_id) -> bool:
        return False

    output = await ChromeHook(ready, CommitGateHook(wait))(call(), None, None)
    assert output["hookSpecificOutput"]["permissionDecision"] == "deny"
    assert calls == []
