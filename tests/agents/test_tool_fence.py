from jarvis.sdk.tool_fence import ToolFence


async def test_the_fence_denies_a_named_tool_under_any_server():
    fence = ToolFence(frozenset({"mail_send"}))
    for name in ("mcp__jarvis__mail_send", "mcp__other__mail_send"):
        output = await fence({"tool_name": name}, None, None)
        assert output["hookSpecificOutput"]["permissionDecision"] == "deny"


async def test_the_fence_passes_every_other_tool():
    fence = ToolFence(frozenset({"mail_send"}))
    assert await fence({"tool_name": "mcp__jarvis__mail_read"}, None, None) == {}
    assert await fence({"tool_name": "Bash"}, None, None) == {}
