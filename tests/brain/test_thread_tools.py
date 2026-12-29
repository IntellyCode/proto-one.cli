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
    assert "speak-tool" in text_of(result) and SPEAK in text_of(result)


async def test_recall_of_a_missing_name_lists_the_closest_names(tools):
    text = text_of(await handler(tools, "speak-tol"))
    assert "No thread" in text and "speak-tool" in text
    assert "No thread" in text_of(await handler(tools, "lease"))


async def test_recall_of_a_path_or_a_traversing_name_answers_not_found_and_reads_nothing(
    tmp_path, tools
):
    (tmp_path / "secret.md").write_text("OUTSIDE\n")
    absolute = str(tmp_path / "secret")
    assert "No thread" in text_of(await handler(tools, absolute))
    assert "No thread" in text_of(await handler(tools, "../../secret"))


async def test_recall_returns_the_thread_and_the_interpretation_of_one_name_as_it_stands(
    tmp_path, tools
):
    notes = Notes(tmp_path, tmp_path / "skills", 1000)
    notes.interpretations.draft("speak-tool").save("Speaking", "In short.", True, "You want less.")
    path = notes.interpretations.root / "open" / "speak-tool.md"
    path.write_text(path.read_text() + "\nOnly at night.\n")

    recalled = text_of(await handler(ThreadTools(notes, interpretations=True), "speak-tool"))

    assert SPEAK in recalled
    assert "Interpretation speak-tool" in recalled
    assert "You want less." in recalled
    assert recalled.endswith("\nOnly at night.\n")
    assert "No thread" in text_of(await handler(ThreadTools(notes, interpretations=True), "lunch"))


async def test_recall_without_interpretations_knows_threads_alone(tmp_path, tools):
    Notes(tmp_path, tmp_path / "skills", 1000).interpretations.draft("lunch").save(
        "L", "S.", True, "E."
    )

    assert "No thread" in text_of(await handler(tools, "lunch"))
    [recall] = tools.tools
    assert "interpretation" not in recall.description + str(recall.input_schema())


async def test_recall_of_a_near_name_suggests_an_interpretation_when_the_interpretations_are_on(
    tmp_path, tools
):
    notes = Notes(tmp_path, tmp_path / "skills", 1000)
    notes.interpretations.draft("lunch").save("L", "S.", True, "E.")

    missed = text_of(await handler(ThreadTools(notes, interpretations=True), "lunchs"))

    assert "Closest" in missed and "lunch" in missed
