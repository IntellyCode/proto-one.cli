from pathlib import Path

from loguru import logger

from jarvis.owner_skills.skill_folder import SkillFolder
from tests.owner_skills.test_owner_skills import folder_of_skills, write


def test_the_folder_lists_valid_skills_sorted(tmp_path: Path):
    found = SkillFolder(folder_of_skills(tmp_path)).all()

    assert [skill.name for skill in found] == ["coder", "writer"]
    assert found[1].description == "Writes reports"
    assert found[1].text == "## Steps\nWrite."
    assert found[1].folder == tmp_path / "skills" / "writer"


def test_broken_and_descriptionless_skills_are_logged_and_left_out(tmp_path: Path):
    messages: list[str] = []
    sink = logger.add(lambda message: messages.append(str(message)), level="WARNING")
    try:
        SkillFolder(folder_of_skills(tmp_path)).all()
    finally:
        logger.remove(sink)

    assert any("broken" in message for message in messages)
    assert any("bare" in message for message in messages)



def test_unquoted_colons_in_a_description_read_leniently(tmp_path: Path):
    write(
        tmp_path,
        "orchestrator",
        "---\nname: orchestrator\n"
        "description: Use when the owner names the orchestrator: understand the intent, plan, "
        "delegate.\nmodel: opus\n---\nBody\n",
    )
    write(tmp_path, "folded", "---\ndescription: Line one: a\n  line two: b\n---\nB\n")

    found = {skill.name: skill for skill in SkillFolder(tmp_path).all()}

    assert found["orchestrator"].description == (
        "Use when the owner names the orchestrator: understand the intent, plan, delegate."
    )
    assert found["orchestrator"].text == "Body"
    assert found["folded"].description == "Line one: a line two: b"
