from jarvis.sdk.chrome_hook import ChromeHook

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
