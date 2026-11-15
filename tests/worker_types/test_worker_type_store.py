import stat
from pathlib import Path

from jarvis.worker_types.skill_file import front_matter
from jarvis.worker_types.worker_type_store import CUT, WorkerTypeStore


def store_at(tmp_path: Path) -> WorkerTypeStore:
    return WorkerTypeStore(tmp_path / "worker_types", 6000)


def test_scan_reads_the_active_types_and_the_retired_ones(tmp_path: Path):
    store = store_at(tmp_path)
    store.create("active-one", "Active", "Active work.", "## The work\nAct.", [], 200.0)
    store.create("retired-one", "Retired", "Retired work.", "## The work\nRest.", [], 100.0)
    store.retire("retired-one", "Too narrow")

    types, unreadable = store.scan()

    assert [(kind.slug, kind.retired) for kind in types] == [
        ("active-one", ""),
        ("retired-one", "Too narrow"),
    ]
    assert unreadable == []


def test_an_unreadable_folder_is_listed_with_its_error(tmp_path: Path):
    store = store_at(tmp_path)
    bad = store.root / "bad"
    bad.mkdir(parents=True)
    (bad / "SKILL.md").write_text("no front matter\n")
    (store.root / "no-file").mkdir()

    types, unreadable = store.scan()

    assert types == []
    assert [slug for slug, _ in unreadable] == ["bad", "no-file"]


def test_a_long_skill_text_reads_cut_with_the_marker(tmp_path: Path):
    store = store_at(tmp_path)
    (store.root / "long").mkdir(parents=True)
    (store.root / "long" / "SKILL.md").write_text(
        "---\nname: Long\nwhen: Long work.\n---\n" + "x" * 7000
    )

    assert store.get("long").skill == "x" * 6000 + "\n\n" + CUT


def test_create_writes_version_one_in_a_private_folder(tmp_path: Path):
    store = store_at(tmp_path)

    kind = store.create(
        "email-drafts",
        "Email drafts",
        "Drafting an email.",
        "## The work\nDraft.",
        ["K-1"],
        100.0,
    )

    path = store.root / "email-drafts" / "SKILL.md"
    assert (kind.version, kind.tasks) == (1, ["K-1"])
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700


def test_create_on_an_existing_folder_returns_none_and_keeps_it(tmp_path: Path):
    store = store_at(tmp_path)
    folder = store.root / "email-drafts"
    folder.mkdir(parents=True)
    seed = "---\nname: Mine\nwhen: My own.\n---\nOWNER\n"
    (folder / "SKILL.md").write_text(seed)

    assert store.create("email-drafts", "e", "w", "s", [], 1.0) is None
    assert (folder / "SKILL.md").read_text() == seed


def test_a_revision_keeps_the_owner_front_matter_keys(tmp_path: Path):
    store = store_at(tmp_path)
    folder = store.root / "email-drafts"
    folder.mkdir(parents=True)
    seed = (
        "---\n"
        "name: Email drafts\n"
        "description: >\n"
        "  Drafting an email.\n"
        "license: MIT\n"
        "allowed-tools: Read, Write\n"
        "version: 1\n"
        "---\n"
        "## The work\n"
        "Draft.\n"
    )
    (folder / "SKILL.md").write_text(seed)

    revised = store.revise(
        "email-drafts", "Drafting a reply.", "## The work\nDraft a reply.", 200.0
    )

    front, _ = front_matter((folder / "SKILL.md").read_text())
    assert front["license"] == "MIT"
    assert front["allowed-tools"] == "Read, Write"
    assert front["description"] == "Drafting a reply."
    assert "when" not in front
    assert (revised.version, revised.when) == (2, "Drafting a reply.")
    assert (folder / "history" / "v1.md").read_text() == seed


def test_retire_and_restore_keep_the_file_byte_for_byte(tmp_path: Path):
    store = store_at(tmp_path)
    folder = store.root / "email-drafts"
    folder.mkdir(parents=True)
    seed = (
        "---\n"
        "# The owner's own note.\n"
        "name: Email drafts\n"
        "when: Drafting an email.\n"
        "license: MIT\n"
        "mood: careful\n"
        "---\n"
        "## The work\n"
        "Draft.\n"
    )
    (folder / "SKILL.md").write_text(seed)

    assert store.retire("email-drafts", "Too narrow") is True
    assert (store.root / ".retired" / "email-drafts" / "SKILL.md").read_text() == seed

    assert store.restore("email-drafts") is True
    assert (folder / "SKILL.md").read_text() == seed
    assert not (store.root / ".retired" / "email-drafts.reason").exists()


def test_retiring_an_unknown_slug_is_false(tmp_path: Path):
    store = store_at(tmp_path)
    store.root.mkdir(parents=True)

    assert store.retire("none-here", "Too narrow") is False


def test_a_slug_with_a_path_is_refused(tmp_path: Path):
    store = store_at(tmp_path)
    store.root.mkdir(parents=True)
    outside = tmp_path / "outside"
    outside.mkdir()
    seed = "---\nname: Outside\nwhen: Outside work.\n---\nSkill.\n"
    (outside / "SKILL.md").write_text(seed)

    assert store.retire("../outside", "r") is False
    assert (outside / "SKILL.md").read_text() == seed
    assert not (store.root / ".retired").exists()


def test_a_retired_type_reads_its_reason(tmp_path: Path):
    store = store_at(tmp_path)
    store.create(
        "email-drafts", "Email drafts", "Drafting an email.", "## The work\nDraft.", [], 100.0
    )
    store.retire("email-drafts", "Too narrow")

    kind = store.get("email-drafts")

    assert (kind.skill, kind.version, kind.retired) == ("## The work\nDraft.", 1, "Too narrow")
