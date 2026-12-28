import json
from pathlib import Path

import pytest

from jarvis.memory.memory_folder import MemoryFolder
from tests.memory.samples import memory_file

SKILL = (
    "---\nname: supplier-emails\ndescription: Drafts supplier emails.\n---\n\n# Supplier emails\n"
)
OWNERS = "---\nname: writing-style\ndescription: The owner's voice.\n---\n\n# Writing style\n"


@pytest.fixture
def folder(tmp_path: Path) -> MemoryFolder:
    return MemoryFolder(tmp_path / "memory", tmp_path / "skills", 1000)


def test_an_absent_folder_reads_as_an_empty_memory_and_no_skills(folder: MemoryFolder):
    assert folder.memory() == ""
    assert folder.owned() == [] and folder.slugs() == []
    assert folder.skill("supplier-emails") == ""


def test_write_stores_the_memory_file_and_a_new_skill_it_then_owns(
    folder: MemoryFolder, tmp_path: Path
):
    refused = folder.write(
        {"MEMORY.md": memory_file(), "skills/supplier-emails/SKILL.md": SKILL}, set()
    )
    assert refused == []
    assert folder.memory() == memory_file()
    assert (tmp_path / "skills" / "supplier-emails" / "SKILL.md").read_text() == SKILL
    assert json.loads((tmp_path / "memory" / "skills.json").read_text()) == ["supplier-emails"]
    assert folder.write({"skills/supplier-emails/SKILL.md": SKILL + "more\n"}, set()) == []
    assert folder.skill("supplier-emails") == SKILL + "more\n"
    assert folder.owned() == ["supplier-emails"]


def test_write_refuses_an_owners_skill_without_his_instruction(
    folder: MemoryFolder, tmp_path: Path
):
    (tmp_path / "skills" / "writing-style").mkdir(parents=True)
    (tmp_path / "skills" / "writing-style" / "SKILL.md").write_text(OWNERS)
    changed = {
        "MEMORY.md": memory_file("- kept\n"),
        "skills/writing-style/SKILL.md": OWNERS + "new\n",
    }
    assert folder.write(changed, set()) == ["skills/writing-style/SKILL.md"]
    assert folder.skill("writing-style") == OWNERS
    assert folder.memory() == memory_file("- kept\n")
    assert folder.write(changed, {"writing-style"}) == []
    assert folder.skill("writing-style") == OWNERS + "new\n"
    assert folder.owned() == []


@pytest.mark.parametrize(
    ("files", "match"),
    [
        ({"MEMORY.md": memory_file("x" * 1000)}, "characters, over 1000"),
        ({"MEMORY.md": "- Alex drinks tea.\n"}, "lacks the sections"),
        ({"MEMORY.md": memory_file() + "## Proposed rules\nnone\n"}, "lacks the sections"),
        (
            {"MEMORY.md": memory_file().replace("## Recent\n", "")},
            "lacks the sections",
        ),
        ({"notes.md": "x"}, "outside the memory folder"),
        ({"skills/Supplier/SKILL.md": SKILL}, "outside the memory folder"),
        ({"skills/cad-changes/SKILL.md": SKILL}, "name: cad-changes"),
    ],
)
def test_write_refuses_a_file_outside_its_contract_and_writes_nothing(
    folder: MemoryFolder, files: dict[str, str], match: str
):
    with pytest.raises(ValueError, match=match):
        folder.write({"MEMORY.md": memory_file("- kept\n"), **files}, set())
    assert folder.memory() == ""


def test_create_writes_the_headings_and_no_entries_on_an_absent_file(
    folder: MemoryFolder, tmp_path: Path
):
    folder.create()
    text = (tmp_path / "memory" / "MEMORY.md").read_text()
    assert text == "## Facts\n\n## Standing preferences\n\n## Recent\n\n## Mistakes\n"
    assert folder.memory() == text
    assert folder.write({"MEMORY.md": text}, set()) == []


@pytest.mark.parametrize("existing", ["", "- kept\n", "No headings here.\r\n"])
def test_create_leaves_an_existing_file_as_it_is(folder: MemoryFolder, tmp_path: Path, existing):
    path = tmp_path / "memory" / "MEMORY.md"
    path.parent.mkdir(parents=True)
    path.write_bytes(existing.encode())
    folder.create()
    assert path.read_bytes() == existing.encode()
