import pytest

from jarvis.memory.thread_folder import ThreadFolder


@pytest.fixture
def folder(tmp_path) -> ThreadFolder:
    return ThreadFolder(tmp_path / "threads")


def test_a_new_thread_is_created_in_its_folder(folder):
    assert folder.create("open", "speak-tool", "Speak tool: spoken or held.\n")
    assert folder.thread("speak-tool").folder == "open"
    assert (folder.root / "open" / "speak-tool.md").read_text() == "Speak tool: spoken or held.\n"


def test_a_new_thread_with_a_slug_in_either_folder_is_refused_and_nothing_changes(folder):
    folder.create("open", "speak-tool", "open text\n")
    folder.create("closed", "cad-units", "closed text\n")
    before = {path: path.read_bytes() for path in folder.root.glob("*/*.md")}
    assert folder.create("closed", "speak-tool", "other\n") is False
    assert folder.create("open", "cad-units", "other\n") is False
    assert {path: path.read_bytes() for path in folder.root.glob("*/*.md")} == before


def test_a_replace_in_another_folder_moves_the_thread(folder):
    folder.create("open", "speak-tool", "first\n")
    folder.replace("speak-tool", "closed", "second\n")
    assert not (folder.root / "open" / "speak-tool.md").exists()
    assert folder.thread("speak-tool").folder == "closed"
    assert folder.thread("speak-tool").text == "second\n"


def test_a_bad_path_or_slug_raises_before_anything_is_written(folder):
    with pytest.raises(ValueError):
        ThreadFolder.address("threads/later/speak-tool.md")
    with pytest.raises(ValueError):
        ThreadFolder.address("threads/open/Speak Tool.md")
    with pytest.raises(ValueError):
        folder.create("open", "../escape", "text\n")
    assert not folder.root.exists()


def test_the_index_lists_open_threads_before_closed_ones_with_each_first_line(folder):
    folder.create("closed", "cad-units", "CAD units: settled on millimetres.\nMore.\n")
    folder.create("open", "speak-tool", "Speak tool: spoken or held.\n")
    assert folder.index() == (
        "- speak-tool: Speak tool: spoken or held.\n- cad-units: CAD units: settled on millimetres."
    )


def test_the_index_is_empty_without_threads(folder):
    assert folder.index() == ""
    assert folder.threads() == []


def test_a_read_by_an_absolute_path_or_a_traversing_name_finds_nothing(folder, tmp_path):
    (tmp_path / "secret.md").write_text("OUTSIDE\n")
    assert folder.thread(str(tmp_path / "secret")) is None
    assert folder.thread("../../secret") is None
