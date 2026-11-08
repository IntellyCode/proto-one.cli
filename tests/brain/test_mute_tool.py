import jsonschema

from jarvis.brain.jarvis_tools import JarvisTools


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


async def test_without_a_listening_port_the_tool_is_absent(tasks, context, memory):
    tools = make_tools(tasks, context, memory, None)
    assert "mute" not in tools.names
