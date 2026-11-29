from claude_agent_sdk import tool
from loguru import logger

from jarvis.brain.jarvis_tools import JarvisTools
from jarvis.sdk.tool_reply import text

EMPTY = {"type": "object", "properties": {}}


def by_name(tools: JarvisTools, name: str):
    return next(definition for definition in tools.tools if definition.name == name)


def text_of(result: dict) -> str:
    return result["content"][0]["text"]


async def remember_place(args: dict) -> dict:
    return text(f"Remembered {args['path']}.")


async def test_extra_tools_are_served_and_report_their_result():
    seen = []
    extra = tool(
        "remember_place",
        "Remembers where something is.",
        {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]},
    )(remember_place)
    tools = JarvisTools(lambda name, args, result: seen.append((name, args, result)), extra=[extra])
    assert tools.names == ["remember_place"]
    result = await by_name(tools, "remember_place").handler({"path": "/notes"})
    assert text_of(result) == "Remembered /notes."
    assert seen == [("remember_place", {"path": "/notes"}, "Remembered /notes.")]


async def test_a_call_logs_the_text_its_tool_returned():
    async def refuse(args: dict) -> dict:
        return text("No session carries that name")

    tools = JarvisTools(
        lambda name, args, result: None, extra=[tool("refuse", "Refuses.", EMPTY)(refuse)]
    )
    lines: list[str] = []
    sink = logger.add(lines.append, format="{message}")
    try:
        await by_name(tools, "refuse").handler({})
    finally:
        logger.remove(sink)

    assert any("Tool refuse returned: No session carries that name" in line for line in lines)


async def test_a_raising_tool_is_logged_and_answers_that_it_failed():
    async def boom(args: dict) -> dict:
        raise ValueError("boom")

    seen = []
    tools = JarvisTools(
        lambda name, args, result: seen.append(name), extra=[tool("boom", "Raises.", EMPTY)(boom)]
    )
    lines: list[str] = []
    sink = logger.add(lines.append, format="{level} {message}")
    try:
        reply = await by_name(tools, "boom").handler({})
    finally:
        logger.remove(sink)

    assert text_of(reply) == "The tool failed: boom"
    assert reply["is_error"] is True
    assert any("ERROR Tool boom raised with {}" in line for line in lines)
    assert any("Tool boom returned: The tool failed: boom" in line for line in lines)
    assert seen == []


def test_the_server_is_named_jarvis():
    assert JarvisTools(lambda name, args, result: None).server()["name"] == "jarvis"


def test_judged_lists_the_served_tools_inside_the_judged_set_in_server_order():
    extra = [tool(name, name, EMPTY)(remember_place) for name in ("a", "b", "c")]
    tools = JarvisTools(
        lambda name, args, result: None, extra=extra, judged=frozenset({"c", "a", "missing"})
    )
    assert tools.judged == ["a", "c"]
    assert tools.names == ["a", "b", "c"]
    assert JarvisTools(lambda name, args, result: None, extra=extra).judged == []
