from jarvis.brain.jarvis_tools import JarvisTools
from jarvis.tools import Act, Tool
from jarvis.tools.reply import EMPTY_SCHEMA, text


def noted(name: str) -> Tool:
    async def run(args: dict) -> dict:
        return text(f"Noted {name}.")

    return Tool(name, name, EMPTY_SCHEMA, Act.LOOK, run)


async def test_extra_tools_are_served_and_report_their_result():
    seen = []
    tools = JarvisTools(
        lambda name, args, result: seen.append((name, args, result)),
        extra=[noted("note")],
        tool_timeout_s=60.0,
    )
    assert tools.names() == ["note"]
    result = await tools.wrapped[0].handler({"path": "/notes"})
    assert result["content"][0]["text"] == "Noted note."
    assert seen == [("note", {"path": "/notes"}, "Noted note.")]


def test_the_server_is_named_jarvis():
    tools = JarvisTools(lambda name, args, result: None, tool_timeout_s=60.0)
    assert tools.server("jarvis")["name"] == "jarvis"
