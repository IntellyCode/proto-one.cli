from pathlib import Path

from jarvis.skills.learned_skill_store import LearnedSkillStore
from jarvis.skills.skill_migration import SkillMigration


def seed(source: Path) -> None:
    for index in range(4):
        folder = source / f"type-{index}"
        (folder / "history").mkdir(parents=True)
        (folder / "SKILL.md").write_text(
            f"---\nname: type-{index}\nwhen: Work {index}.\nversion: 2\ntasks: [a, b]\n---\nBody.\n"
        )
        (folder / "history" / "v1.md").write_text("old")
    for index in (4, 5):
        folder = source / ".retired" / f"type-{index}"
        folder.mkdir(parents=True)
        (folder / "SKILL.md").write_text(f"---\nname: type-{index}\nwhen: Old.\n---\nBody.\n")
        (source / ".retired" / f"type-{index}.reason").write_text("Too narrow")


def snapshot(root: Path) -> dict[str, str]:
    return {str(p.relative_to(root)): p.read_text() for p in root.rglob("*") if p.is_file()}


def test_the_migration_copies_six_types_and_leaves_the_source_unchanged(tmp_path: Path):
    source = tmp_path / "worker_types"
    seed(source)
    before = snapshot(source)
    store = LearnedSkillStore(tmp_path / "skills")

    SkillMigration(source, store, set()).run()

    assert snapshot(source) == before
    assert sorted(p.name for p in store.active.iterdir()) == [f"type-{i}" for i in range(4)]
    assert sorted(p.name for p in store.retired.iterdir() if p.is_dir()) == ["type-4", "type-5"]
    assert (store.retired / "type-4.reason").read_text() == "Too narrow"
    assert (store.active / "type-0" / "history" / "v1.md").read_text() == "old"
    assert (store.root / ".claude-plugin" / "plugin.json").is_file()
    kind = store.get("type-0")
    assert (kind.when, kind.version, kind.tasks) == ("Work 0.", 2, ["a", "b"])
    assert "when" not in (store.active / "type-0" / "SKILL.md").read_text()
    assert store.get("type-4").retired == "Too narrow"


def test_retired_skills_stay_retired_and_owner_names_stay_with_the_owner(tmp_path: Path):
    source = tmp_path / "worker_types"
    seed(source)
    store = LearnedSkillStore(tmp_path / "skills")

    SkillMigration(source, store, {"type-1"}).run()

    assert not (store.active / "type-1").exists()
    store.retire("type-0", "Done")
    (store.retired / "type-0" / "extra").write_text("x")
    SkillMigration(source, store, set()).run()

    assert not (store.active / "type-0").exists()
    assert not (store.active / "type-1").exists()
    assert (store.retired / "type-0" / "extra").is_file()
