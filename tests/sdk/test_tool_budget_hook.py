from jarvis.sdk.tool_budget_hook import ToolBudgetHook


def call(tool_name: str, **tool_input) -> dict:
    return {"hook_event_name": "PreToolUse", "tool_name": tool_name, "tool_input": tool_input}


def denied(output: dict) -> bool:
    return output.get("hookSpecificOutput", {}).get("permissionDecision") == "deny"


async def test_denies_the_call_after_the_cap():
    hook = ToolBudgetHook(cap=4)
    outputs = [await hook(call("Read", file_path=f"{i}.md"), None, None) for i in range(5)]
    assert outputs[:4] == [{}, {}, {}, {}]
    assert denied(outputs[4])


async def test_denies_the_third_identical_call():
    hook = ToolBudgetHook(cap=50)
    outputs = [await hook(call("Grep", pattern="x", path="a"), None, None) for _ in range(3)]
    assert outputs[:2] == [{}, {}]
    assert denied(outputs[2])
    assert await hook(call("Grep", path="a", pattern="y"), None, None) == {}
