from jarvis.sdk.repeat_breaker_hook import RepeatBreakerHook


def call(tool_name: str, **tool_input) -> dict:
    return {"hook_event_name": "PreToolUse", "tool_name": tool_name, "tool_input": tool_input}


def denied(output: dict) -> bool:
    return output.get("hookSpecificOutput", {}).get("permissionDecision") == "deny"


async def test_two_identical_calls_pass_and_the_third_is_denied():
    hook = RepeatBreakerHook()
    outputs = [await hook(call("Grep", pattern="x", path="a"), None, None) for _ in range(3)]
    assert outputs[:2] == [{}, {}]
    assert denied(outputs[2])
    assert outputs[2]["hookSpecificOutput"]["permissionDecisionReason"] == (
        "Identical Grep call repeated 3 times"
    )


async def test_a_thousand_distinct_calls_all_pass():
    hook = RepeatBreakerHook()
    outputs = [await hook(call("Read", file_path=f"{i}.md"), None, None) for i in range(1000)]
    assert outputs == [{}] * 1000
