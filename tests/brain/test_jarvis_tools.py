import asyncio

import claude_agent_sdk
from claude_agent_sdk import tool
from loguru import logger

from jarvis.brain.jarvis_tools import ALWAYS_LOADED, JarvisTools, _listed_tools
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
    tools = JarvisTools(
        lambda name, args, result: seen.append((name, args, result)),
        extra=[extra],
        tool_timeout_s=60.0,
    )
    assert tools.names == ["remember_place"]
    result = await by_name(tools, "remember_place").handler({"path": "/notes"})
    assert text_of(result) == "Remembered /notes."
    assert seen == [("remember_place", {"path": "/notes"}, "Remembered /notes.")]


async def test_a_call_logs_the_text_its_tool_returned():
    async def refuse(args: dict) -> dict:
        return text("No session carries that name")

    tools = JarvisTools(
        lambda name, args, result: None,
        extra=[tool("refuse", "Refuses.", EMPTY)(refuse)],
        tool_timeout_s=60.0,
    )
    lines: list[str] = []
    sink = logger.add(lines.append, format="{message}")
    try:
        await by_name(tools, "refuse").handler({})
    finally:
        logger.remove(sink)

    assert any("Tool returned: name=refuse outcome=ok took_s=" in line for line in lines)


async def test_a_raising_tool_is_logged_and_answers_that_it_failed():
    async def boom(args: dict) -> dict:
        raise ValueError("boom")

    seen = []
    tools = JarvisTools(
        lambda name, args, result: seen.append(name),
        extra=[tool("boom", "Raises.", EMPTY)(boom)],
        tool_timeout_s=60.0,
    )
    lines: list[str] = []
    sink = logger.add(lines.append, format="{level} {message}")
    try:
        reply = await by_name(tools, "boom").handler({})
    finally:
        logger.remove(sink)

    assert text_of(reply) == "The tool failed: boom"
    assert reply["is_error"] is True
    assert any("ERROR Tool boom raised" in line for line in lines)
    assert any("Tool returned: name=boom outcome=failed" in line for line in lines)
    assert seen == []


def test_the_server_is_named_jarvis():
    assert (
        JarvisTools(lambda name, args, result: None, tool_timeout_s=60.0).server()["name"]
        == "jarvis"
    )


def test_judged_lists_the_served_tools_inside_the_judged_set_in_server_order():
    extra = [tool(name, name, EMPTY)(remember_place) for name in ("a", "b", "c")]
    tools = JarvisTools(
        lambda name, args, result: None,
        extra=extra,
        judged=frozenset({"c", "a", "missing"}),
        tool_timeout_s=60.0,
    )
    assert tools.judged == ["a", "c"]
    assert tools.names == ["a", "b", "c"]
    assert (
        JarvisTools(lambda name, args, result: None, extra=extra, tool_timeout_s=60.0).judged == []
    )


def test_always_loaded_tools_carry_the_flag_and_the_others_carry_none():
    extra = [tool(name, name, EMPTY)(remember_place) for name in ("a", "b")]
    tools = JarvisTools(
        lambda name, args, result: None,
        extra=extra,
        always_loaded=frozenset({"a"}),
        tool_timeout_s=60.0,
    )
    wire = {definition.name: definition for definition in _listed_tools(tools.server()["instance"])}
    assert wire["a"].meta == {ALWAYS_LOADED: True}
    assert wire["b"].meta is None


def test_a_listed_name_served_by_no_tool_is_skipped_without_failing():
    tools = JarvisTools(
        lambda name, args, result: None, always_loaded=frozenset({"mute"}), tool_timeout_s=60.0
    )
    assert _listed_tools(tools.server()["instance"]) == []


def test_the_sdk_serves_the_built_tools_from_its_tools_list_handler():
    assert claude_agent_sdk.__version__ == "0.2.190", (
        "JarvisTools.server reads the SDK's tools/list handler; re-check that reach on upgrade"
    )
    extra = [tool(name, name, EMPTY)(remember_place) for name in ("a", "b")]
    tools = JarvisTools(lambda name, args, result: None, extra=extra, tool_timeout_s=60.0)
    instance = tools.server()["instance"]
    assert "tools/list" in instance._request_handlers
    assert [definition.name for definition in _listed_tools(instance)] == ["a", "b"]


async def test_a_call_past_the_tool_timeout_answers_the_stop_result():
    never = asyncio.Event()

    async def hang(args):
        await never.wait()
        return text("never")

    tools = JarvisTools(
        lambda name, args, result: None,
        tool_timeout_s=0.05,
        extra=[tool("hang", "Waits.", EMPTY)(hang)],
    )
    result = await by_name(tools, "hang").handler({})
    assert text_of(result) == "The tool stopped after 0.05 s"
    assert result["is_error"] is True
