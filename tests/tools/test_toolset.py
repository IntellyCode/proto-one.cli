"""How one tool is served: its time limit, its errors, who holds it and what builds at all."""

import asyncio

import claude_agent_sdk
import pytest
from loguru import logger
from mcp.types import CallToolRequestParams

from jarvis.mac.access_error import AccessError
from jarvis.mac.osa_error import OsaError
from jarvis.tools import Act, SendApproval, Tool, Toolset
from jarvis.tools.reply import EMPTY_SCHEMA, text
from jarvis.tools.toolset import ALWAYS_LOADED, _listed_tools

SEND_SCHEMA = {"type": "object", "properties": {"confirm": {"type": "string"}}}


async def call(toolset: Toolset, name: str, args: dict | None = None) -> tuple[str, bool]:
    server = toolset.server("jarvis")["instance"]
    handler = server._request_handlers["tools/call"].handler
    result = await handler(None, CallToolRequestParams(name=name, arguments=args or {}))
    result = getattr(result, "root", result)
    failed = getattr(result, "is_error", None) or getattr(result, "isError", None)
    return "\n".join(part.text for part in result.content), bool(failed)


def made(run, name="probe", act=Act.LOOK, **flags) -> Tool:
    schema = SEND_SCHEMA if act is Act.SEND else EMPTY_SCHEMA
    return Tool(name, "Probes.", schema, act, run, **flags)


async def answered(args: dict) -> dict:
    return text("done")


def raising(error: Exception):
    async def run(args: dict) -> dict:
        raise error

    return run


@pytest.mark.parametrize(
    "run, reply",
    [
        (raising(ValueError("The path is closed.")), "The path is closed."),
        (raising(RuntimeError("Mail refused.")), "Mail refused."),
        (raising(TimeoutError("osascript took too long")), "osascript took too long"),
        (raising(AccessError("Automation of Mail is off.")), "Automation of Mail is off."),
        (raising(OsaError("Mail did not answer.")), "Mail did not answer."),
        (raising(KeyError("app")), "The tool failed: 'app'"),
    ],
)
async def test_an_error_answers_its_sentence_as_an_error(run, reply):
    assert await call(Toolset([made(run)], 5.0), "probe") == (reply, True)


async def test_a_call_past_its_limit_is_stopped():
    async def hang(args: dict) -> dict:
        await asyncio.Event().wait()

    assert await call(Toolset([made(hang)], 0.01), "probe") == (
        "The tool stopped after 0.01 s",
        True,
    )


async def test_each_call_logs_one_line_and_is_heard_unless_it_stopped_or_crashed():
    heard, lines = [], []
    toolset = Toolset(
        [
            made(answered, "fine"),
            made(raising(ValueError("no")), "refused"),
            made(raising(KeyError("x")), "crashed"),
        ],
        5.0,
        heard=lambda name, args, reply: heard.append((name, reply)),
    )
    sink = logger.add(lines.append, format="{message}")
    try:
        for name in toolset.names():
            await call(toolset, name)
    finally:
        logger.remove(sink)
    assert heard == [("fine", "done"), ("refused", "no")]
    returned = [line.split(" took_s")[0] for line in lines if line.startswith("Tool returned")]
    assert returned == [
        "Tool returned: name=fine outcome=ok",
        "Tool returned: name=refused outcome=failed",
        "Tool returned: name=crashed outcome=failed",
    ]


def test_names_follow_the_act_and_agents_get_the_tools_marked_for_them():
    toolset = Toolset(
        [
            made(answered, "look", agents=True),
            made(answered, "change", Act.CHANGE, agents=True),
            made(answered, "judged", Act.JUDGED),
            made(answered, "send", Act.SEND),
        ],
        5.0,
    )
    assert toolset.names(Act.JUDGED, Act.SEND) == ["judged", "send"]
    assert toolset.for_agents().names() == ["look", "change"]


@pytest.mark.parametrize("act", [Act.JUDGED, Act.SEND])
def test_a_tool_above_change_refuses_agents(act):
    with pytest.raises(ValueError, match="agents"):
        made(answered, act=act, agents=True)


def test_a_send_without_a_code_refuses_to_build():
    with pytest.raises(ValueError, match="confirm"):
        Tool("post", "Posts.", EMPTY_SCHEMA, Act.SEND, answered)


async def test_a_send_answers_its_preview_before_anything_leaves():
    sent = []
    approval = SendApproval()

    async def post(args: dict) -> dict:
        async def run() -> str:
            sent.append(args)
            return "Sent."

        return await approval.send("post", args, "To Kim: hi", run)

    reply, _ = await call(Toolset([made(post, "post", Act.SEND)], 5.0), "post")
    assert reply.startswith("Staged; nothing is sent yet.") and not sent


def served_meta(toolset: Toolset) -> dict:
    instance = toolset.server("jarvis")["instance"]
    return {listed.name: listed.meta for listed in _listed_tools(instance)}


def test_always_loaded_tools_carry_the_flag_and_the_others_carry_none():
    assert claude_agent_sdk.__version__ == "0.2.190", (
        "Toolset.server reads the SDK's tools/list handler; re-check that reach on upgrade"
    )
    toolset = Toolset(
        [made(answered, "a"), made(answered, "b")], 5.0, always_loaded=frozenset({"a", "gone"})
    )
    assert served_meta(toolset) == {"a": {ALWAYS_LOADED: True}, "b": None}


def test_two_tools_of_one_name_refuse_to_build():
    tools = [made(answered), made(answered, act=Act.SEND)]
    with pytest.raises(ValueError, match="probe"):
        Toolset(tools, None)
