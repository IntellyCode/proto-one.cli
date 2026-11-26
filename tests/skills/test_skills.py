from pathlib import Path

from jarvis.skills.skills import SKILLS_HEADING, Skills


def test_plugins_lists_the_owner_root_that_exists(tmp_path: Path):
    assert Skills(tmp_path).plugins() == [tmp_path]


def test_plugins_is_empty_without_a_root_or_with_a_missing_one(tmp_path: Path):
    assert Skills(None).plugins() == []
    assert Skills(tmp_path / "absent").plugins() == []


def test_listing_names_each_skill_with_its_description(tmp_path: Path):
    for name, text in {
        "alpha": "---\nname: alpha\ndescription: Does the first thing.\n---\nBody",
        "beta": "---\nname: beta\ndescription: >\n  Does the\n  second thing.\n---\n",
        "plain": "no front matter",
    }.items():
        (tmp_path / "skills" / name).mkdir(parents=True)
        (tmp_path / "skills" / name / "SKILL.md").write_text(text)
    (tmp_path / "skills" / "empty").mkdir()
    assert Skills(tmp_path).listing() == (
        f"{SKILLS_HEADING}\n\n- plugins:alpha: Does the first thing.\n"
        "- plugins:beta: Does the second thing."
    )


def test_listing_is_none_without_skills(tmp_path: Path):
    assert Skills(None).listing() is None
    assert Skills(tmp_path).listing() is None
