import jsonschema
from loguru import logger

from jarvis.brain.jarvis_tools import JarvisTools
from tests.brain.fakes import make_task_tools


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
        lambda name, args, result: None,
        listening=listening,
        task_tools=make_task_tools(tasks, memory.turns),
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
        "task_result",
        "message_task",
        "cancel_task",
        "relaunch_task",
        "answer_task",
        "task_status",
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
    assert text_of(result) == "Listening stops when this reply ends; the reply ends here."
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


def test_responder_prompt_names_every_plan_f_tool(prompts):
    rendered = prompts.text("responder")
    tools = (
        "recall_about",
        "forget",
        "restore_memory",
        "correct_memory",
        "unpin",
        "off_record",
        "trace",
        "sleep_on",
        "briefing",
        "waiting_thoughts",
    )
    assert [tool for tool in tools if f"`{tool}`" not in rendered] == []


async def test_without_a_listening_port_the_tool_is_absent(tasks, context, memory):
    tools = make_tools(tasks, context, memory, None)
    assert "mute" not in tools.names
