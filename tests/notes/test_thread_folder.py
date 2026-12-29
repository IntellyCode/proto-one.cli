import datetime

import pytest

from jarvis.notes.thread_folder import ThreadFolder

SPEAK = "Speak tool: spoken or held.\n\n## Summary\nThe tool speaks or holds.\n"
CAD = (
    "CAD units: settled on millimetres.\n\n## Summary\nUnits are millimetres.\n\n"
    "## Where it stands\nSettled.\n"
)


@pytest.fixture
def folder(tmp_path) -> ThreadFolder:
    return ThreadFolder(tmp_path / "threads")


def test_a_new_thread_is_created_in_its_folder(folder):
    assert folder.create("open", "speak-tool", SPEAK)
    assert folder.thread("speak-tool").folder == "open"
    assert (folder.root / "open" / "speak-tool.md").read_text() == SPEAK


def test_a_new_thread_with_a_slug_in_either_folder_is_refused_and_nothing_changes(folder):
    folder.create("open", "speak-tool", SPEAK)
    folder.create("closed", "cad-units", CAD)
    before = {path: path.read_bytes() for path in folder.root.glob("*/*.md")}
    assert folder.create("closed", "speak-tool", SPEAK) is False
    assert folder.create("open", "cad-units", SPEAK) is False
    assert {path: path.read_bytes() for path in folder.root.glob("*/*.md")} == before


def test_a_replace_in_another_folder_moves_the_thread(folder):
    folder.create("open", "speak-tool", SPEAK)
    folder.replace("speak-tool", "closed", CAD)
    assert not (folder.root / "open" / "speak-tool.md").exists()
    assert folder.thread("speak-tool").folder == "closed"
    assert folder.thread("speak-tool").text == CAD


def test_a_bad_path_or_slug_raises_before_anything_is_written(folder):
    with pytest.raises(ValueError):
        ThreadFolder.address("threads/later/speak-tool.md")
    with pytest.raises(ValueError):
        ThreadFolder.address("threads/open/Speak Tool.md")
    with pytest.raises(ValueError):
        folder.create("open", "../escape", SPEAK)
    assert not folder.root.exists()


def test_create_and_replace_raise_on_an_invalid_thread_and_write_nothing(folder):
    folder.create("open", "speak-tool", SPEAK)
    with pytest.raises(ValueError):
        folder.create("open", "new-thread", "Subheading only.\n")
    with pytest.raises(ValueError):
        folder.replace("speak-tool", "closed", "# Heading\n\n## Summary\nText.\n")
    assert not (folder.root / "open" / "new-thread.md").exists()
    assert folder.thread("speak-tool").text == SPEAK


def test_subheading_and_summary_read_the_first_line_and_the_summary_section(folder):
    text = (
        "Speak tool: spoken or held.\n\n## Said\nthe owner wrote `## Summary` here\n\n"
        "## Summary\nThe tool speaks.\n"
    )
    folder.create("open", "speak-tool", text)
    thread = folder.thread("speak-tool")
    assert thread.subheading == "Speak tool: spoken or held."
    assert thread.summary == "The tool speaks."
    assert thread.section("Said") == "the owner wrote `## Summary` here"


def test_a_thread_without_summary_text_is_invalid_with_its_reason(folder):
    assert ThreadFolder.check(SPEAK) is None
    assert ThreadFolder.check("Subheading.\n\n## Summary\n\n") == (
        "The thread has no text under ## Summary."
    )
    assert ThreadFolder.check("\n## Summary\nText.\n") is not None
    assert ThreadFolder.check("# Heading\n\n## Summary\nText.\n") is not None


def test_apply_creates_replaces_edits_and_refuses_as_stated(folder):
    assert folder.apply("threads/open/speak-tool.md", SPEAK)
    assert folder.apply("threads/open/speak-tool.md", CAD.replace("CAD units", "Speak tool"))
    assert folder.thread("speak-tool").subheading == "Speak tool: settled on millimetres."
    edit = "--- replace\nUnits are millimetres.\n+++\nUnits are millimetres in the CAD folder."
    assert folder.apply("threads/open/speak-tool.md", edit)
    assert "in the CAD folder." in folder.thread("speak-tool").text
    absent = "--- replace\nx\n+++\ny"
    assert folder.apply("threads/open/missing.md", absent) is False
    broken = "--- replace\n## Summary\nUnits are millimetres in the CAD folder.\n+++\n"
    assert folder.apply("threads/open/speak-tool.md", broken) is False
    assert "## Summary" in folder.thread("speak-tool").text


def test_close_appends_the_reason_and_moves_the_thread(folder):
    folder.create("open", "cad-units", CAD)
    today = datetime.date(2026, 12, 18)
    assert folder.close("cad-units", "Settled  by the owner.", today)
    thread = folder.thread("cad-units")
    assert thread.folder == "closed"
    assert thread.text.endswith(
        "## Where it stands\nSettled.\nClosed in review on 2026-12-18: Settled by the owner.\n"
    )
    assert folder.close("cad-units", "again", today) is False


def test_close_refuses_a_thread_without_where_it_stands(folder):
    folder.create("open", "speak-tool", SPEAK)
    assert folder.close("speak-tool", "done", datetime.date(2026, 12, 18)) is False
    assert folder.thread("speak-tool").folder == "open"


def test_the_index_lists_open_summaries_and_closed_subheadings(folder):
    folder.create("closed", "cad-units", CAD)
    folder.create("open", "speak-tool", SPEAK)
    index = folder.index()
    assert "Open threads: 1" in index
    assert "speak-tool" in index and "Speak tool: spoken or held." in index
    assert "The tool speaks or holds." in index
    assert "cad-units" in index and "CAD units: settled on millimetres." in index


def test_the_index_leaves_out_an_empty_group_and_is_empty_without_threads(folder):
    assert folder.index() == ""
    folder.create("closed", "cad-units", CAD)
    assert folder.index() == "## Closed threads\n- cad-units: CAD units: settled on millimetres."


def test_review_lists_open_threads_with_their_open_questions(folder):
    folder.create(
        "open",
        "speak-tool",
        SPEAK + "\n## Open questions\nWhether she answers\nby Friday.\n",
    )
    folder.create("open", "cad-units", SPEAK.replace("speak-tool", "cad-units"))
    folder.create("closed", "old", CAD)
    changed = folder.thread("speak-tool").changed.isoformat()
    assert folder.review() == [
        f"- cad-units (last changed {changed}): none",
        f"- speak-tool (last changed {changed}): Whether she answers by Friday.",
    ]


def test_a_read_by_an_absolute_path_or_a_traversing_name_finds_nothing(folder, tmp_path):
    (tmp_path / "secret.md").write_text("OUTSIDE\n")
    assert folder.thread(str(tmp_path / "secret")) is None
    assert folder.thread("../../secret") is None
