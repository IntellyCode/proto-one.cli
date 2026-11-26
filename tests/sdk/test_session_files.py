from pathlib import Path

from claude_agent_sdk._internal.sessions import _canonicalize_path, _get_project_dir

from jarvis.sdk.session_files import SessionFiles

FIRST = "11111111-1111-4111-8111-111111111111"
SECOND = "22222222-2222-4222-8222-222222222222"


def project(cwd: Path) -> Path:
    folder = _get_project_dir(_canonicalize_path(str(cwd)))
    folder.mkdir(parents=True)
    return folder


def transcript(folder: Path, session_id: str, with_folder: bool = False) -> Path:
    path = folder / f"{session_id}.jsonl"
    path.write_text("{}\n")
    if with_folder:
        (folder / session_id).mkdir()
        (folder / session_id / "tool-results").write_text("x")
    return path


def test_delete_removes_the_file_and_the_folder_of_that_session_only(tmp_path: Path):
    folder = project(tmp_path)
    gone = transcript(folder, FIRST, with_folder=True)
    kept = transcript(folder, SECOND)
    SessionFiles(tmp_path).delete(FIRST)
    assert not gone.exists()
    assert not (folder / FIRST).exists()
    assert kept.exists()


def test_delete_ignores_names_that_are_not_session_ids(tmp_path: Path):
    folder = project(tmp_path)
    other = folder / "notes.jsonl"
    other.write_text("x")
    files = SessionFiles(tmp_path)
    files.delete("notes")
    files.delete("../" + FIRST)
    assert other.exists()


def test_clear_removes_every_session_and_leaves_other_names(tmp_path: Path):
    folder = project(tmp_path)
    transcript(folder, FIRST, with_folder=True)
    transcript(folder, SECOND)
    other = folder / "memory"
    other.mkdir()
    SessionFiles(tmp_path).clear()
    assert [path.name for path in folder.iterdir()] == ["memory"]


def test_a_cwd_without_a_project_folder_holds_nothing_to_remove(tmp_path: Path):
    files = SessionFiles(tmp_path / "unused")
    files.delete(FIRST)
    files.clear()


def test_another_cwd_keeps_its_transcripts(tmp_path: Path):
    mine, theirs = tmp_path / "mine", tmp_path / "theirs"
    mine.mkdir()
    theirs.mkdir()
    project(mine)
    kept = transcript(project(theirs), FIRST)
    SessionFiles(mine).clear()
    SessionFiles(mine).delete(FIRST)
    assert kept.exists()
