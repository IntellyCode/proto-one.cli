import hashlib

from jarvis.character.character_seeder import CharacterSeeder
from jarvis.personality.core_character import CoreCharacter
from tests.fakes.owner import owner

TEMPERAMENT = [
    "Curious about mechanisms more than headlines.",
    "Dry humour, used sparingly.",
    "Patient with hard questions, impatient with vagueness, including my own.",
    "Calm when wrong.",
]


async def test_seeding_core_md_yields_four_seed_traits(store, core, config, clock):
    path = config.paths.config_dir / "personality" / "core.md"
    before = path.read_bytes()
    version = await CharacterSeeder(store, core, owner(), config, clock).seed()
    seeds = await store.personality.traits(["seed"])
    assert [t.text for t in seeds] == TEMPERAMENT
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
    section = core.section("Temperament")
    assert await store.kv.get("character.seed_sha256") == hashlib.sha256(
        section.encode()
    ).hexdigest()
    assert await CharacterSeeder(store, core, owner(), config, clock).seed() is None


async def test_a_changed_temperament_reseeds_with_denis_edit(store, core, config, clock, tmp_path):
    await CharacterSeeder(store, core, owner(), config, clock).seed()
    edited = tmp_path / "core.md"
    edited.write_text(
        core.text().replace("Calm when wrong.", "Calm when wrong, quick to say so.")
    )
    version = await CharacterSeeder(store, CoreCharacter(edited), owner(), config, clock).seed()
    assert (version.version_id, version.status, version.probe_scores) == (
        "PV-2",
        "active",
        {"gate": "owner"},
    )
    seeds = await store.personality.traits(["seed"])
    assert seeds[-1].text == "Calm when wrong, quick to say so."
    [revision] = [r for r in await store.personality.revisions(seeds[-1].trait_id)
                  if r.op == "denis_edit"]
    assert (revision.old_text, revision.author) == ("Calm when wrong.", "denis")
