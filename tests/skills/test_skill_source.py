from pathlib import Path

import pytest
from loguru import logger

from jarvis.skills.lenient_front_matter import front_matter
from jarvis.skills.skill_source import SkillSource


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


def test_the_folder_lists_valid_skills_sorted(tmp_path: Path):
    found = SkillSource(folder_of_skills(tmp_path)).all()

    assert [skill.name for skill in found] == ["coder", "writer"]
    assert found[1].description == "Writes reports"
    assert found[1].text == "## Steps\nWrite."
    assert found[1].folder == tmp_path / "skills" / "writer"


def test_broken_and_descriptionless_skills_are_logged_and_left_out(tmp_path: Path):
    messages: list[str] = []
    sink = logger.add(lambda message: messages.append(str(message)), level="WARNING")
    try:
        SkillSource(folder_of_skills(tmp_path)).all()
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

    found = {skill.name: skill for skill in SkillSource(tmp_path).all()}

    assert found["orchestrator"].description == (
        "Use when the owner names the orchestrator: understand the intent, plan, delegate."
    )
    assert found["orchestrator"].text == "Body"
    assert found["folded"].description == "Line one: a line two: b"


def test_a_missing_folder_reads_as_empty_without_a_warning(tmp_path: Path):
    messages: list[str] = []
    sink = logger.add(lambda message: messages.append(str(message)), level="WARNING")
    try:
        found = SkillSource(tmp_path / "absent").all()
    finally:
        logger.remove(sink)

    assert found == []
    assert messages == []


def test_front_matter_splits_the_mapping_from_the_body():
    text = "---\nname: Email drafts\nversion: 2\n---\n## The work\nDraft.\n"

    front, body = front_matter(text)

    assert front == {"name": "Email drafts", "version": 2}
    assert body == "## The work\nDraft.\n"


@pytest.mark.parametrize(
    "text",
    [
        "name: Email drafts\n---\nSkill.\n",
        "---\nname: Email drafts\nSkill.\n",
        "---\n- 1\n- 2\n---\nSkill.\n",
        "---\nname: [unclosed\n---\nSkill.\n",
    ],
)
def test_an_unreadable_front_matter_block_raises_value_error(text: str):
    with pytest.raises(ValueError):
        front_matter(text)
