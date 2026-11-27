import subprocess
from pathlib import Path

import pytest

from jarvis.memory.memory_folder import MemoryFolder
from tests.memory.samples import memory_file

SKILL = "---\nname: cad-sketching\ndescription: Sketches.\n---\n\n# CAD sketching\n"
IDENTITY = ("-c", "user.name=Denis", "-c", "user.email=denis@example.com")


def git(path: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(path), *args], capture_output=True, text=True, check=True
    ).stdout.strip()


@pytest.fixture
def skills(tmp_path: Path) -> Path:
    path = tmp_path / "skills"
    path.mkdir()
    git(path, "init", "-q")
    (path / "notes").mkdir()
    (path / "notes" / "SKILL.md").write_text("---\nname: notes\n---\n")
    git(path, *IDENTITY, "add", "-A")
    git(path, *IDENTITY, "commit", "-qm", "Initial skills")
    return path


def test_owner_edits_commit_as_the_default_identity_before_the_pass_commit(
    tmp_path: Path, skills: Path
):
    git(skills, "config", "user.name", "Denis")
    git(skills, "config", "user.email", "denis@example.com")
    (skills / "notes" / "SKILL.md").write_text("---\nname: notes\n---\nedited\n")
    folder = MemoryFolder(tmp_path / "memory", skills, 1000)
    folder.write(
        {"MEMORY.md": memory_file(), "skills/cad-sketching/SKILL.md": SKILL},
        set(),
        {"skills/cad-sketching/SKILL.md": "cad-sketching: mistake entry, track spacing"},
    )
    log = git(skills, "log", "--format=%an|%cn|%ae|%s").splitlines()
    assert log == [
        "Jarvis|Jarvis|jarvis@localhost|cad-sketching: mistake entry, track spacing",
        "Denis|Denis|denis@example.com|Owner edits",
        "Denis|Denis|denis@example.com|Initial skills",
    ]
    assert git(skills, "status", "--porcelain") == ""


def test_each_skill_is_its_own_commit(tmp_path: Path, skills: Path):
    folder = MemoryFolder(tmp_path / "memory", skills, 1000)
    other = SKILL.replace("cad-sketching", "supplier-emails")
    folder.write(
        {"skills/cad-sketching/SKILL.md": SKILL, "skills/supplier-emails/SKILL.md": other}, set()
    )
    assert git(skills, "log", "--format=%s").splitlines() == [
        "supplier-emails: update",
        "cad-sketching: update",
        "Initial skills",
    ]


def test_a_folder_without_a_repository_still_writes(tmp_path: Path):
    folder = MemoryFolder(tmp_path / "memory", tmp_path / "plain", 1000)
    folder.write({"skills/cad-sketching/SKILL.md": SKILL}, set(), {})
    assert folder.skill("cad-sketching") == SKILL


def test_a_reply_path_line_carries_a_summary_and_a_quote():
    from jarvis.brain.memory_pass import reply_files

    reply = (
        "=== skills/a-b/SKILL.md summary: a-b: new entry instructed: \"change a b\"\nbody\n"
        "=== skills/c/SKILL.md summary: c: update\nbody\n"
    )
    _, quotes, summaries = reply_files(reply)
    assert quotes == {"skills/a-b/SKILL.md": "change a b"}
    assert summaries == {"skills/a-b/SKILL.md": "a-b: new entry", "skills/c/SKILL.md": "c: update"}


def test_a_repository_at_the_plugin_folder_keeps_the_history_of_the_skills_under_it(
    tmp_path: Path,
):
    plugin = tmp_path / "plugin"
    skills = plugin / "skills"
    skills.mkdir(parents=True)
    (plugin / "other.txt").write_text("a\n")
    git(plugin, "init", "-q")
    git(plugin, "config", "user.name", "Denis")
    git(plugin, "config", "user.email", "denis@example.com")
    git(plugin, "add", "-A")
    git(plugin, "commit", "-qm", "Initial")
    (plugin / "other.txt").write_text("b\n")
    folder = MemoryFolder(tmp_path / "memory", skills, 1000)
    folder.write(
        {"MEMORY.md": memory_file(), "skills/cad-sketching/SKILL.md": SKILL},
        set(),
        {"skills/cad-sketching/SKILL.md": "cad-sketching: mistake entry"},
    )
    log = git(plugin, "log", "--format=%an|%s").splitlines()
    assert log == ["Jarvis|cad-sketching: mistake entry", "Denis|Initial"]
    assert git(plugin, "status", "--porcelain") == "M other.txt"


def test_a_skills_folder_outside_a_repository_keeps_no_history(tmp_path: Path):
    skills = tmp_path / "skills"
    skills.mkdir()
    folder = MemoryFolder(tmp_path / "memory", skills, 1000)
    folder.write({"MEMORY.md": memory_file(), "skills/cad-sketching/SKILL.md": SKILL}, set())
    assert (skills / "cad-sketching" / "SKILL.md").read_text() == SKILL
    assert not list(tmp_path.rglob(".git"))
