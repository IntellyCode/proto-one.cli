from pathlib import Path

from jarvis.show.artifact import Artifact
from jarvis.show.artifact_store import ArtifactStore


def write(path: Path, text: str) -> Path:
    path.write_text(text)
    return path


def test_save_copies_the_files_and_writes_the_manifest(tmp_path: Path):
    source = tmp_path / "source"
    source.mkdir()
    first = write(source / "bracket.svg", "<svg/>")
    second = write(source / "notes.txt", "notes")
    store = ArtifactStore(tmp_path / "artifacts")

    artifact = store.save("AR-1", "Robot bracket", "A bracket.", "T-1", [first, second], 100.0)

    folder = store.folder("AR-1")
    assert (folder / "bracket.svg").read_text() == "<svg/>"
    assert (folder / "notes.txt").read_text() == "notes"
    manifest = Artifact.model_validate_json((folder / "artifact.json").read_text())
    assert manifest == artifact
    assert artifact.main == "bracket.svg"
    assert artifact.files == ["bracket.svg", "notes.txt"]


def test_two_sources_with_one_name_take_the_second_prefix(tmp_path: Path):
    first_dir = tmp_path / "one"
    second_dir = tmp_path / "two"
    first_dir.mkdir()
    second_dir.mkdir()
    first = write(first_dir / "a.svg", "<svg id='one'/>")
    second = write(second_dir / "a.svg", "<svg id='two'/>")
    store = ArtifactStore(tmp_path / "artifacts")

    artifact = store.save("AR-1", "Two drawings", "", "T-1", [first, second], 100.0)

    assert artifact.files == ["a.svg", "2-a.svg"]
    assert (store.folder("AR-1") / "2-a.svg").read_text() == "<svg id='two'/>"


def test_a_source_named_like_the_manifest_keeps_its_content(tmp_path: Path):
    source = tmp_path / "source"
    source.mkdir()
    first = write(source / "a.txt", "a")
    second = write(source / "artifact.json", '{"mine": 1}')
    store = ArtifactStore(tmp_path / "artifacts")

    artifact = store.save("AR-1", "Manifest", "", "T-1", [first, second], 100.0)

    assert artifact.files == ["a.txt", "2-artifact.json"]
    assert (store.folder("AR-1") / "2-artifact.json").read_text() == '{"mine": 1}'
    assert store.get("AR-1").files == ["a.txt", "2-artifact.json"]


def test_two_sources_whose_names_differ_in_letter_case_both_survive(tmp_path: Path):
    one = tmp_path / "one"
    two = tmp_path / "two"
    one.mkdir()
    two.mkdir()
    first = write(one / "Notes.txt", "first")
    second = write(two / "notes.txt", "second")
    store = ArtifactStore(tmp_path / "artifacts")

    artifact = store.save("AR-1", "Notes", "", "T-1", [first, second], 100.0)

    assert artifact.files == ["Notes.txt", "2-notes.txt"]
    assert (store.folder("AR-1") / "Notes.txt").read_text() == "first"
    assert (store.folder("AR-1") / "2-notes.txt").read_text() == "second"
    assert sorted(path.name for path in store.folder("AR-1").iterdir()) == [
        "2-notes.txt",
        "Notes.txt",
        "artifact.json",
    ]
    assert store.get("AR-1").files == ["Notes.txt", "2-notes.txt"]


def test_all_is_newest_first(tmp_path: Path):
    source = write(tmp_path / "a.svg", "<svg/>")
    store = ArtifactStore(tmp_path / "artifacts")
    store.save("AR-1", "Old", "", "T-1", [source], 100.0)
    store.save("AR-2", "New", "", "T-1", [source], 200.0)

    assert [artifact.artifact_id for artifact in store.all()] == ["AR-2", "AR-1"]


def test_search_ranks_more_words_first_and_leaves_out_a_miss(tmp_path: Path):
    source = write(tmp_path / "a.svg", "<svg/>")
    store = ArtifactStore(tmp_path / "artifacts")
    store.save("AR-1", "Robot bracket", "A bracket for the arm.", "T-1", [source], 100.0)
    store.save("AR-2", "Robot sketch", "A sketch of the robot.", "T-1", [source], 200.0)
    store.save("AR-3", "Spare part", "A drawing of a spare part.", "T-1", [source], 300.0)

    found = store.search("robot bracket", 10)

    assert [artifact.artifact_id for artifact in found] == ["AR-1", "AR-2"]


def test_search_without_a_query_returns_the_newest(tmp_path: Path):
    source = write(tmp_path / "a.svg", "<svg/>")
    store = ArtifactStore(tmp_path / "artifacts")
    store.save("AR-1", "Old", "", "T-1", [source], 100.0)
    store.save("AR-2", "New", "", "T-1", [source], 200.0)

    assert [artifact.artifact_id for artifact in store.search(None, 1)] == ["AR-2"]


def test_get_of_an_unknown_id_is_none(tmp_path: Path):
    store = ArtifactStore(tmp_path / "artifacts")

    assert store.get("AR-42") is None


def test_a_missing_root_gives_no_artifacts(tmp_path: Path):
    store = ArtifactStore(tmp_path / "artifacts")

    assert store.all() == []


def test_search_matches_word_starts(tmp_path: Path):
    source = write(tmp_path / "a.svg", "<svg/>")
    store = ArtifactStore(tmp_path / "artifacts")
    store.save("AR-1", "Bracket for the robot", "", "T-1", [source], 100.0)

    assert [artifact.artifact_id for artifact in store.search("brack", 10)] == ["AR-1"]


def test_a_save_leaves_the_artifact_folder_and_no_partial_folder(tmp_path: Path):
    source = tmp_path / "notes.txt"
    source.write_text("notes")
    store = ArtifactStore(tmp_path / "artifacts")
    store.save("AR-1", "Notes", "Notes.", "K-1", [source], 1.0)
    assert sorted(path.name for path in (tmp_path / "artifacts").iterdir()) == ["AR-1"]
    assert [artifact.artifact_id for artifact in store.all()] == ["AR-1"]


def test_latest_names_the_newest_save_of_a_task(tmp_path: Path):
    source = tmp_path / "a.svg"
    source.write_text("<svg/>")
    store = ArtifactStore(tmp_path / "artifacts")
    store.save("AR-1", "One", "First.", "K-1", [source], 100.0)
    store.save("AR-2", "Two", "Second.", "K-1", [source], 300.0)
    store.save("AR-3", "Three", "Other task.", "K-2", [source], 500.0)
    assert store.latest("K-1") == 300.0
    assert store.latest("K-9") == 0.0
