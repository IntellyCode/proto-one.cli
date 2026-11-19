from pathlib import Path

from jarvis.owner_skills import OwnerSkills
from tests.fakes.owner import owner


def write(root: Path, name: str, text: str) -> None:
    (root / name).mkdir()
    (root / name / "SKILL.md").write_text(text)


def skill_text(description: str, body: str) -> str:
    return f"---\nname: x\ndescription: {description}\n---\n\n{body}\n"


def folder_of_skills(tmp_path: Path) -> Path:
    skills = tmp_path / "skills"
    skills.mkdir(exist_ok=True)
    write(skills, "writer", skill_text("Writes\n  reports", "## Steps\nWrite."))
    write(skills, "coder", skill_text("Codes.", "Code well."))
    (skills / "no-file").mkdir()
    write(skills, ".hidden", skill_text("Hidden.", "Secret."))
    write(skills, "broken", "Body without a front matter block\n")
    write(skills, "bare", "---\nname: bare\n---\nBody\n")
    return skills


def plugin_of_skills(tmp_path: Path) -> Path:
    plugin = tmp_path / "plugin"
    plugin.mkdir()
    (plugin / "skills").symlink_to(folder_of_skills(tmp_path))
    return plugin


async def built(tmp_path: Path) -> OwnerSkills:
    skills = OwnerSkills(plugin_of_skills(tmp_path), owner())
    await skills.refresh()
    return skills


async def test_the_list_is_empty_until_the_first_refresh(tmp_path: Path):
    skills = OwnerSkills(plugin_of_skills(tmp_path), owner())

    assert "holds no skills yet" in skills.menu()
    await skills.refresh()
    assert "- coder: Codes." in skills.menu()


async def test_menu_lists_one_line_per_skill(tmp_path: Path):
    skills = await built(tmp_path)

    assert skills.menu() == (
        "## My skills\n"
        f"The skills Denis writes for working with Claude, in {(tmp_path / 'skills').resolve()}; "
        "every worker "
        "runs them itself through its Skill tool, and naming one in `skills` when I start a task "
        "puts its text in the worker's instructions from the start.\n"
        "- coder: Codes.\n"
        "- writer: Writes reports"
    )


def test_menu_with_no_skills_names_the_resolved_skills_folder(tmp_path: Path):
    skills = OwnerSkills(plugin_of_skills(tmp_path), owner())

    assert skills.menu() == f"## My skills\n{(tmp_path / 'skills').resolve()} holds no skills yet."


async def test_admit_keeps_known_names_in_order_and_names_the_unknown(tmp_path: Path):
    skills = await built(tmp_path)

    assert skills.admit(["writer", "nope", "coder", "writer", "gone"]) == (
        ["writer", "coder"],
        "No skill is called nope, gone; the task runs without them.",
    )
    assert skills.admit(["coder"]) == (["coder"], None)
    assert skills.admit([]) == ([], None)


async def test_section_carries_the_chosen_skills(tmp_path: Path):
    skills = await built(tmp_path)

    assert skills.section(["writer", "coder"]) == (
        "## Your skills\n"
        "The skills Denis writes for working with Claude live in "
        f"{(tmp_path / 'skills').resolve()}; your Skill tool runs one by name, and the files a "
        "skill names sit in its folder there.\n\n"
        "## Your skill: writer\n## Steps\nWrite.\n\n"
        "## Your skill: coder\nCode well."
    )


async def test_section_without_names_holds_the_skills_block_only(tmp_path: Path):
    skills = await built(tmp_path)

    assert skills.section([]).startswith("## Your skills\n")
    assert "## Your skill:" not in skills.section([])
    assert "## Your skill:" not in skills.section(["gone"])
