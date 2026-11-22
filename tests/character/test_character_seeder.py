import hashlib

from jarvis.personality.core_character import CoreCharacter
from tests.character.samples import SEED_TRAITS, seed
from tests.fakes.owner import owner


async def test_seeding_core_md_stores_the_traits_of_the_seed_pass(
    store, gateway, prompts, core, config, clock
):
    path = config.paths.config_dir / "personality" / "core.md"
    before = path.read_bytes()
    version = await seed(store, gateway, prompts, core, config, clock)
    seeds = await store.personality.traits(["seed"])
    assert [t.text for t in seeds] == SEED_TRAITS
    assert {(t.family, t.strength, t.origin, t.stage) for t in seeds} == {
        ("character", 0.8, "seed_core", "seed")
    }
    assert path.read_bytes() == before
    assert (version.version_id, version.status) == ("PV-1", "active")
    assert version.probe_scores is None
    revisions = [r for t in seeds for r in await store.personality.revisions(t.trait_id)]
    assert {(r.op, r.author, r.personality_version) for r in revisions} == {
        ("create", "personality:seed", "PV-1")
    }
    assert sorted(version.rev_ids) == sorted(r.rev_id for r in revisions)
    assert await store.kv.get("character.seed_sha256") == hashlib.sha256(
        core.source().encode()
    ).hexdigest()
    [opened] = gateway.opens
    assert (opened["role"], opened["effort"]) == ("personality", "medium")
    assert gateway.sessions[0].prompts == [f"core.md:\n{core.text()}"]


async def test_an_unchanged_core_md_asks_nothing(store, gateway, prompts, core, config, clock):
    await seed(store, gateway, prompts, core, config, clock)
    assert await seed(store, gateway, prompts, core, config, clock) is None
    assert len(gateway.opens) == 1


async def test_a_changed_core_md_reseeds_with_denis_edit(
    store, gateway, prompts, core, config, clock, tmp_path
):
    await seed(store, gateway, prompts, core, config, clock)
    edited = tmp_path / "core.md"
    edited.write_text(core.source() + "\n\nI am calm when wrong and quick to say so.\n")
    changed = [*SEED_TRAITS[:3], "Calm when wrong, quick to say so.", *SEED_TRAITS[4:]]
    version = await seed(
        store, gateway, prompts, CoreCharacter(edited, owner(), "Jarvis"), config, clock, changed
    )
    assert (version.version_id, version.status, version.probe_scores) == (
        "PV-2",
        "active",
        {"gate": "owner"},
    )
    seeds = await store.personality.traits(["seed"])
    assert [t.text for t in seeds] == changed
    [revision] = [r for t in seeds for r in await store.personality.revisions(t.trait_id)
                  if r.op == "denis_edit"]
    assert (revision.old_text, revision.author) == ("Calm when wrong.", "denis")
