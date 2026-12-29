import pytest

from jarvis.brain.thread_tools import ThreadTools
from jarvis.memory.thread_folder import ThreadFolder
from tests.fakes.served import served

SPEAK = "Speak tool: spoken or held.\n\n## Summary\nThe tool speaks or holds.\n"


def text_of(result):
    return result["content"][0]["text"]


@pytest.fixture
def tools(tmp_path) -> ThreadTools:
    folder = ThreadFolder(tmp_path / "threads")
    folder.create("open", "speak-tool", SPEAK)
    return ThreadTools(folder)


async def handler(tools: ThreadTools, name: str):
    [definition] = served(tools.tools)
    return await definition.handler({"name": name})


async def test_recall_returns_the_thread_whole_with_its_folder(tools):
    result = await handler(tools, "speak-tool")
    assert text_of(result) == (f"Thread speak-tool (open):\n\n{SPEAK}")


async def test_recall_of_a_missing_name_lists_the_closest_names(tools):
    assert text_of(await handler(tools, "speak-tol")) == (
        "No thread speak-tol. Closest: speak-tool."
    )
    assert text_of(await handler(tools, "lease")) == "No thread lease."


async def test_recall_of_a_path_or_a_traversing_name_answers_not_found_and_reads_nothing(
    tmp_path, tools
):
    (tmp_path / "secret.md").write_text("OUTSIDE\n")
    absolute = str(tmp_path / "secret")
    assert text_of(await handler(tools, absolute)) == f"No thread {absolute}."
    assert text_of(await handler(tools, "../../secret")) == "No thread ../../secret."
