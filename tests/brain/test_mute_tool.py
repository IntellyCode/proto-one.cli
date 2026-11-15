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


async def test_the_mute_tool_arms_the_acknowledging_reply(tasks, context, memory):
    listening = FakeListening()
    tools = make_tools(tasks, context, memory, listening)
    result = await by_name(tools, "mute").handler({})
    assert text_of(result) == "Listening stops when this reply ends; the reply ends here."
    assert listening.requests == ["said_for_else"]


async def test_without_a_listening_port_the_tool_is_absent(tasks, context, memory):
    tools = make_tools(tasks, context, memory, None)
    assert "mute" not in tools.names
