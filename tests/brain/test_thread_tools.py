import pytest

from jarvis.brain.thread_tools import ThreadTools
from jarvis.notes import Notes
from tests.fakes.served import served

SPEAK = "Speak tool: spoken or held.\n\n## Summary\nThe tool speaks or holds.\n"


def text_of(result):
    return result["content"][0]["text"]


@pytest.fixture
def tools(tmp_path) -> ThreadTools:
    (tmp_path / "threads" / "open").mkdir(parents=True)
    (tmp_path / "threads" / "open" / "speak-tool.md").write_text(SPEAK)
    return ThreadTools(Notes(tmp_path, tmp_path / "skills", 1000))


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


async def test_recall_returns_the_thread_and_the_essay_of_one_name_as_it_stands(tmp_path, tools):
    notes = Notes(tmp_path, tmp_path / "skills", 1000)
    notes.essays.draft("speak-tool").save("Speaking", "In short.", True, "You want less.")
    path = notes.essays.root / "open" / "speak-tool.md"
    path.write_text(path.read_text() + "\nOnly at night.\n")

    recalled = text_of(await handler(ThreadTools(notes, essays=True), "speak-tool"))

    assert recalled.startswith(f"Thread speak-tool (open):\n\n{SPEAK}\n\nEssay speak-tool (open, ")
    assert "You want less." in recalled
    assert recalled.endswith("\nOnly at night.\n")
    assert text_of(await handler(ThreadTools(notes, essays=True), "lunch")) == (
        "No thread or essay lunch."
    )


async def test_recall_without_essays_knows_threads_alone(tmp_path, tools):
    Notes(tmp_path, tmp_path / "skills", 1000).essays.draft("lunch").save("L", "S.", True, "E.")

    assert text_of(await handler(tools, "lunch")) == "No thread lunch."
    [recall] = tools.tools
    assert "essay" not in recall.description + str(recall.input_schema())


async def test_recall_of_a_near_name_suggests_an_essay_when_the_essays_are_on(tmp_path, tools):
    notes = Notes(tmp_path, tmp_path / "skills", 1000)
    notes.essays.draft("lunch").save("L", "S.", True, "E.")

    missed = text_of(await handler(ThreadTools(notes, essays=True), "lunchs"))

    assert missed == "No thread or essay lunchs. Closest: lunch."
