from pathlib import Path

from loguru import logger

from jarvis.skills.skills import BUNDLED_PLUGIN, SKILLS_HEADING, Skills


def add_skill(root: Path, name: str, text: str) -> None:
    (root / "skills" / name).mkdir(parents=True)
    (root / "skills" / name / "SKILL.md").write_text(text)


def test_plugins_lists_the_bundled_root_then_the_owner_root_that_exist(tmp_path: Path):
    bundled, owner = tmp_path / "bundled", tmp_path / "owner"
    bundled.mkdir()
    owner.mkdir()
    assert Skills(bundled, owner).plugins() == [bundled, owner]


def test_plugins_skips_a_missing_or_absent_root(tmp_path: Path):
    bundled = tmp_path / "bundled"
    bundled.mkdir()
    assert Skills(bundled, None).plugins() == [bundled]
    assert Skills(bundled, tmp_path / "absent").plugins() == [bundled]
    assert Skills(tmp_path / "absent", None).plugins() == []


def test_the_repository_bundles_both_skills_of_the_memory_pass():
    names = {path.parent.name for path in (BUNDLED_PLUGIN / "skills").glob("*/SKILL.md")}
    assert {"landau-thinking", "skill-template"} <= names
    assert (BUNDLED_PLUGIN / ".claude-plugin" / "plugin.json").is_file()
    listing = Skills(BUNDLED_PLUGIN, None).listing()
    assert listing is not None and "- jarvis:landau-thinking: " in listing


def test_listing_names_each_skill_of_both_plugins_under_the_plugin_name(tmp_path: Path):
    bundled, owner = tmp_path / "bundled", tmp_path / "plugins"
    (bundled / ".claude-plugin").mkdir(parents=True)
    (bundled / ".claude-plugin" / "plugin.json").write_text('{"name": "jarvis"}')
    add_skill(bundled, "core", "---\nname: core\ndescription: Does the core thing.\n---\n")
    for name, text in {
        "alpha": "---\nname: alpha\ndescription: Does the first thing.\n---\nBody",
        "beta": "---\nname: beta\ndescription: >\n  Does the\n  second thing.\n---\n",
        "plain": "no front matter",
    }.items():
        add_skill(owner, name, text)
    (owner / "skills" / "empty").mkdir()
    assert Skills(bundled, owner).listing() == (
        f"{SKILLS_HEADING}\n\n- jarvis:core: Does the core thing.\n"
        "- plugins:alpha: Does the first thing.\n- plugins:beta: Does the second thing."
    )


def test_listing_is_none_without_skills(tmp_path: Path):
    assert Skills(tmp_path / "absent", None).listing() is None
    assert Skills(tmp_path, None).listing() is None


def test_a_description_holding_a_colon_still_lists(tmp_path: Path):
    root = tmp_path / "plugins"
    add_skill(
        root,
        "orchestrator",
        "---\nname: orchestrator\ndescription: Use when he names the orchestrator: plan.\n---\n",
    )
    assert Skills(tmp_path / "absent", root).listing() == (
        f"{SKILLS_HEADING}\n\n- plugins:orchestrator: Use when he names the orchestrator: plan."
    )


def test_log_loaded_writes_one_line_with_the_roots_and_the_skills(tmp_path: Path):
    bundled, owner = tmp_path / "bundled", tmp_path / "plugins"
    add_skill(bundled, "core", "---\nname: core\ndescription: Does the core thing.\n---\n")
    add_skill(owner, "alpha", "---\nname: alpha\ndescription: Does the first thing.\n---\n")
    lines: list[str] = []
    sink = logger.add(lambda message: lines.append(message.record["message"]), level="INFO")
    try:
        Skills(bundled, owner).log_loaded()
    finally:
        logger.remove(sink)
    assert lines == [
        f"Skills loaded: bundled:core, plugins:alpha (plugin roots: {bundled}, {owner})"
    ]
