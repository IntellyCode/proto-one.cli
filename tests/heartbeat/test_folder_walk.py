import os
from pathlib import Path

from loguru import logger

from jarvis.heartbeat.folder_walk import FolderWalk


def make(root: Path, *paths: str):
    for path in paths:
        (root / path).mkdir(parents=True, exist_ok=True)


def test_the_walk_yields_folders_breadth_first_with_sorted_names(tmp_path: Path):
    make(tmp_path, "beta/inner2", "alpha/inner")
    (tmp_path / "z.md").write_text("z")
    (tmp_path / "a.md").write_text("a")
    assert list(FolderWalk(6).folders(tmp_path)) == [
        ("", ["alpha", "beta"], ["a.md", "z.md"]),
        ("alpha", ["inner"], []),
        ("beta", ["inner2"], []),
        ("alpha/inner", [], []),
        ("beta/inner2", [], []),
    ]


def test_hidden_and_skipped_names_stay_out(tmp_path: Path):
    make(tmp_path, ".git", "node_modules", "keep")
    (tmp_path / ".env").write_text("x")
    assert list(FolderWalk(6).folders(tmp_path)) == [
        ("", ["keep"], []),
        ("keep", [], []),
    ]


def test_the_walk_stops_at_its_depth(tmp_path: Path):
    make(tmp_path, "a/b/c")
    assert [relative for relative, _, _ in FolderWalk(1).folders(tmp_path)] == ["", "a"]


def test_a_symlink_cycle_ends(tmp_path: Path):
    make(tmp_path, "a/b")
    (tmp_path / "a" / "b" / "loop").symlink_to(tmp_path / "a")
    walked = list(FolderWalk(10).folders(tmp_path))
    assert walked == [("", ["a"], []), ("a", ["b"], []), ("a/b", ["loop"], [])]


def test_a_folder_that_fails_to_list_is_passed_over(tmp_path: Path, monkeypatch):
    make(tmp_path, "a", "b")
    real_scandir = os.scandir

    def scandir(path):
        if Path(path) == tmp_path / "b":
            raise PermissionError(path)
        return real_scandir(path)

    monkeypatch.setattr(os, "scandir", scandir)
    assert [relative for relative, _, _ in FolderWalk(6).folders(tmp_path)] == ["", "a"]


def test_the_guard_ends_a_large_walk(tmp_path: Path):
    for index in range(10):
        (tmp_path / f"f{index}").mkdir()
    messages = []
    sink = logger.add(lambda message: messages.append(str(message)), level="WARNING")
    try:
        walked = list(FolderWalk(6, guard=3).folders(tmp_path))
    finally:
        logger.remove(sink)
    assert len(walked) == 3
    assert any("reached its guard of 3 folders" in message for message in messages)
