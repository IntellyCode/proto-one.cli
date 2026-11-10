from pathlib import Path

import jsonschema
from loguru import logger

from jarvis.brain.jarvis_tools import JarvisTools

ROOT = Path(__file__).resolve().parents[2]


class FakeListening:
    """Listening gate that records requested mutes and owner switches."""

    def __init__(self):
        self.muted = False
        self.requests: list[str] = []

    def request_mute(self, reason: str):
        """Records the requested reason."""
        self.requests.append(reason)

    def set_owner_muted(self, muted: bool):
        """Records the owner's switch."""
        self.muted = muted


def make_tools(tasks, context, memory, listening) -> JarvisTools:
    return JarvisTools(
        tasks,
        context,
        lambda: ("C-1", "T-4"),
        None,
        memory.memories,
        memory.turns,
        memory.embedder,
        None,
        lambda: "responder-7",
        listening=listening,
    )


def by_name(tools: JarvisTools, name: str):
    return next(definition for definition in tools.tools if definition.name == name)


def text_of(result: dict) -> str:
    return result["content"][0]["text"]


async def test_the_mute_tool_follows_remember_and_has_an_empty_schema(tasks, context, memory):
    listening = FakeListening()
    tools = make_tools(tasks, context, memory, listening)
    assert tools.names == [
        "start_task",
        "task_status",
        "cancel_task",
        "recall_deep",
        "remember",
        "mute",
    ]
    schema = by_name(tools, "mute").input_schema
    assert schema == {"type": "object", "properties": {}}
    jsonschema.validate({}, schema)


async def test_the_mute_tool_arms_the_acknowledging_reply(tasks, context, memory):
    listening = FakeListening()
    tools = make_tools(tasks, context, memory, listening)
    result = await by_name(tools, "mute").handler({})
    assert text_of(result) == "You will stop listening when this reply ends."
    assert listening.requests == ["said_for_else"]


async def test_the_mute_tool_logs_that_the_mind_muted_itself(tasks, context, memory):
    tools = make_tools(tasks, context, memory, FakeListening())
    messages: list[str] = []
    sink = logger.add(lambda message: messages.append(message.record["message"]), level="INFO")
    try:
        await by_name(tools, "mute").handler({})
    finally:
        logger.remove(sink)
    assert messages == ["Mind mutes itself: the speech is meant for someone else"]


async def test_the_mute_rule_is_the_same_positive_rule_in_tool_and_both_prompts(
    tasks, context, memory
):
    description = by_name(make_tools(tasks, context, memory, FakeListening()), "mute").description
    assert description.startswith("Mutes you whenever the speech in front of you is meant for")
    assert "whether the gate opened by your name, by the key or was open" in description
    assert "followed by a comma" in description
    prompt = (ROOT / "config" / "prompts" / "responder.md").read_text()
    stepping_back = " ".join(prompt.split("## Stepping back")[1].split("## ")[0].split())
    assert "whether the gate opened by your name, by the key or was open" in stepping_back
    assert "reply `<|nothing|>` and call `mute`" in stepping_back
    assert "followed by a comma" in stepping_back
    paradigm = " ".join((ROOT / "config" / "prompts" / "PARADIGM.md").read_text().split())
    assert "and whether the gate opened by the name, by the key or was open" in paradigm
    assert "reply `<|nothing|>` and mute yourself with the `mute` tool" in paradigm
    assert "followed by a comma" in paradigm


async def test_without_a_listening_port_the_tool_is_absent(tasks, context, memory):
    tools = make_tools(tasks, context, memory, None)
    assert "mute" not in tools.names
