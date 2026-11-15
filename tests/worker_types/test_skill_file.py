from pathlib import Path

import pytest

from jarvis.worker_types.skill_file import front_matter, read_skill, skill_text
from jarvis.worker_types.worker_type import WorkerType


def write_skill(folder: Path, text: str) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "SKILL.md"
    path.write_text(text)
    return path


def test_skill_text_round_trips_through_read_skill(tmp_path: Path):
    front = {
        "name": "Email drafts",
        "when": "Drafting an email or a reply in the owner's voice.",
        "version": 2,
        "updated_ts": 1763090000.0,
        "tasks": ["K-1", "K-2"],
    }
    skill = '## The work\nDraft the mail with {"a": 1}.'
    path = write_skill(tmp_path / "email-drafts", skill_text(front, skill))

    assert read_skill(path) == WorkerType(slug="email-drafts", skill=skill, **front)


def test_description_reads_as_when(tmp_path: Path):
    text = (
        "---\n"
        "name: CAD sketches\n"
        "description: Sketching parts with him.\n"
        "---\n"
        "## The work\nSketch.\n"
    )
    path = write_skill(tmp_path / "cad-sketches", text)

    kind = read_skill(path)

    assert kind.when == "Sketching parts with him."
    assert kind.version == 1
    assert kind.retired == ""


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
        "---\nwhen: Drafting.\n---\nSkill.\n",
    ],
)
def test_an_unreadable_skill_file_raises_value_error(tmp_path: Path, text: str):
    path = write_skill(tmp_path / "email-drafts", text)

    with pytest.raises(ValueError):
        read_skill(path)
