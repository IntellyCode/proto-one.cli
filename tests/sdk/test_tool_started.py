from jarvis.sdk.tool_started import ToolStarted


def test_carries_the_tool_name():
    assert ToolStarted(name="Read").name == "Read"


def test_equals_another_with_the_same_name():
    assert ToolStarted(name="Read") == ToolStarted(name="Read")
