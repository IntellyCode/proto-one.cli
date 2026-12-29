import asyncio

from jarvis.sdk.commit_gate_hook import REASON, CommitGateHook


def call(tool: str) -> dict:
    return {"hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": {}}


def verdict(answer: bool):
    """Returns an async `wait` answering `answer` and the list of its calls."""
    asked: list[bool] = []

    async def wait(tool_use_id) -> bool:
        asked.append(answer)
        return answer

    return wait, asked


async def test_a_committed_turn_passes_the_call():
    wait, asked = verdict(True)
    assert await CommitGateHook(wait)(call("mcp__jarvis__note"), None, None) == {}
    assert asked == [True]


async def test_a_replaced_turn_denies_the_call_with_the_reason():
    wait, _ = verdict(False)
    output = await CommitGateHook(wait)(call("Bash"), None, None)
    assert output == {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": REASON,
        }
    }
    assert REASON == "The owner kept talking; this turn was replaced."


async def test_speak_and_tool_search_pass_without_waiting():
    wait, asked = verdict(False)
    hook = CommitGateHook(wait)
    assert await hook(call("mcp__jarvis__speak"), None, None) == {}
    assert await hook(call("ToolSearch"), None, None) == {}
    assert asked == []


async def test_a_call_waits_until_the_verdict_arrives():
    release = asyncio.Event()

    async def wait(tool_use_id) -> bool:
        await release.wait()
        return True

    pending = asyncio.create_task(CommitGateHook(wait)(call("Read"), None, None))
    await asyncio.sleep(0.02)
    assert not pending.done()
    release.set()
    assert await asyncio.wait_for(pending, 1.0) == {}
