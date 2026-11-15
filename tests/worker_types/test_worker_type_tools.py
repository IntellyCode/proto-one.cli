from datetime import datetime
from pathlib import Path
from typing import Any

from jarvis.worker_types.worker_type_store import WorkerTypeStore
from jarvis.worker_types.worker_type_tools import WorkerTypeTools
from tests.fakes.owner import owner


async def owner_check() -> bool:
    return True


async def guest_check() -> bool:
    return False


refreshed: list[bool] = []


async def refresh():
    refreshed.append(True)


def store_at(tmp_path: Path) -> WorkerTypeStore:
    return WorkerTypeStore(tmp_path / "worker_types", 6000)


def hands(store: WorkerTypeStore, check) -> WorkerTypeTools:
    return WorkerTypeTools(store, owner(), check, None, refresh)


def handler(tools: WorkerTypeTools, name: str):
    return next(item.handler for item in tools.tools if item.name == name)


def text(result: dict[str, Any]) -> str:
    return result["content"][0]["text"]


def test_the_tools_are_the_listing_then_retire_then_restore(tmp_path: Path):
    tools = hands(store_at(tmp_path), owner_check)

    assert [item.name for item in tools.tools] == [
        "worker_types",
        "retire_worker_type",
        "restore_worker_type",
    ]
    assert tools.tools[0].annotations.read_only_hint is True
    assert tools.tools is not tools.tools


async def test_the_list_shows_an_active_a_retired_type_and_an_unreadable_folder(
    tmp_path: Path,
):
    store = store_at(tmp_path)
    store.create(
        "email-drafts", "Email drafts", "Drafting an email.", "## The work\nDraft.", [], 0.0
    )
    store.create(
        "derivation-review",
        "Derivation review",
        "Checking a derivation.",
        "## The work\nCheck.",
        [],
        1_763_090_000.0,
    )
    store.retire("derivation-review", "Too narrow")
    bad = tmp_path / "worker_types" / "bad"
    bad.mkdir()
    (bad / "SKILL.md").write_text("no front matter\n")
    revised = datetime.fromtimestamp(1_763_090_000.0, None).strftime("%a %d %b %Y")

    result = await handler(hands(store, owner_check), "worker_types")({})

    assert text(result) == "\n".join(
        [
            f"Your worker types, in {tmp_path / 'worker_types'}:",
            "- email-drafts: Email drafts, version 1 — Drafting an email.",
            f"- derivation-review: Derivation review, version 1, revised {revised}, "
            "retired: Too narrow — Checking a derivation.",
            "- bad: unreadable (SKILL.md opens without a front matter block)",
        ]
    )


async def test_showing_one_type_returns_its_whole_skill_text(tmp_path: Path):
    store = store_at(tmp_path)
    store.create(
        "email-drafts", "Email drafts", "Drafting an email.", "## The work\nDraft.", [], 0.0
    )

    result = await handler(hands(store, owner_check), "worker_types")({"type": "email-drafts"})

    assert text(result) == (
        "email-drafts: Email drafts, version 1\nWhen: Drafting an email.\n\n## The work\nDraft."
    )


async def test_showing_an_unreadable_type_names_the_slug(tmp_path: Path):
    store = store_at(tmp_path)
    folder = store.root / "email-drafts"
    folder.mkdir(parents=True)
    (folder / "SKILL.md").write_text("Draft the email.\n")

    result = await handler(hands(store, owner_check), "worker_types")({"type": "email-drafts"})

    assert text(result) == (
        "No readable worker type is called email-drafts; worker_types lists every folder."
    )


async def test_an_unknown_slug_gets_the_refusal_of_each_tool(tmp_path: Path):
    tools = hands(store_at(tmp_path), owner_check)

    assert text(await handler(tools, "worker_types")({"type": "gone"})) == (
        "No readable worker type is called gone; worker_types lists every folder."
    )
    assert text(
        await handler(tools, "retire_worker_type")({"type": "gone", "reason": "Too narrow"})
    ) == "No active worker type is called gone."
    assert text(await handler(tools, "restore_worker_type")({"type": "gone"})) == (
        "No retired worker type is called gone."
    )


async def test_retiring_for_the_owner_sets_the_reason(tmp_path: Path):
    store = store_at(tmp_path)
    store.create(
        "email-drafts", "Email drafts", "Drafting an email.", "## The work\nDraft.", [], 0.0
    )

    result = await handler(hands(store, owner_check), "retire_worker_type")(
        {"type": "email-drafts", "reason": "Too narrow"}
    )

    assert text(result) == (
        "Retired email-drafts; tasks start without it, and restore_worker_type brings it back."
    )
    assert store.get("email-drafts").retired == "Too narrow"


async def test_retiring_from_another_voice_is_refused(tmp_path: Path):
    store = store_at(tmp_path)
    store.create(
        "email-drafts", "Email drafts", "Drafting an email.", "## The work\nDraft.", [], 0.0
    )

    result = await handler(hands(store, guest_check), "retire_worker_type")(
        {"type": "email-drafts", "reason": "Too narrow"}
    )

    assert text(result) == (
        "Retiring a worker type follows Denis's own word; this request came from another voice."
    )
    assert store.get("email-drafts").retired == ""


async def test_restoring_a_retired_type_brings_it_back(tmp_path: Path):
    store = store_at(tmp_path)
    store.create(
        "email-drafts", "Email drafts", "Drafting an email.", "## The work\nDraft.", [], 0.0
    )
    store.retire("email-drafts", "Too narrow")

    await handler(hands(store, owner_check), "restore_worker_type")({"type": "email-drafts"})

    assert store.get("email-drafts").retired == ""
