from jarvis.audio.text_listening import TextListening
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


def by_name(tools: JarvisTools, name: str):
    return next(definition for definition in tools.wrapped if definition.name == name)


def text_of(result: dict) -> str:
    return result["content"][0]["text"]


async def test_the_mute_tool_arms_the_acknowledging_reply():
    listening = FakeListening()
    tools = JarvisTools(lambda name, args, result: None, listening=listening, tool_timeout_s=60.0)
    result = await by_name(tools, "mute").handler({})
    assert text_of(result) == "Listening stops when this reply ends; the reply ends here."
    assert listening.requests == ["said_for_else"]


def test_without_a_listening_port_the_tool_is_absent():
    tools = JarvisTools(lambda name, args, result: None, tool_timeout_s=60.0)
    assert "mute" not in tools.names()


async def test_the_text_port_serves_the_mute_tool_and_records_the_request():
    listening = TextListening()
    tools = JarvisTools(lambda name, args, result: None, listening=listening, tool_timeout_s=60.0)
    assert "mute" in tools.names()
    result = await by_name(tools, "mute").handler({})
    assert text_of(result) == "Listening stops when this reply ends; the reply ends here."
    assert listening.requests == ["said_for_else"]
