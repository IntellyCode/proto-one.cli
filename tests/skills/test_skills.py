from pathlib import Path

from jarvis.skills.skills import Skills


def test_plugins_lists_the_owner_root_that_exists(tmp_path: Path):
    assert Skills(tmp_path).plugins() == [tmp_path]


def test_plugins_is_empty_without_a_root_or_with_a_missing_one(tmp_path: Path):
    assert Skills(None).plugins() == []
    assert Skills(tmp_path / "absent").plugins() == []
