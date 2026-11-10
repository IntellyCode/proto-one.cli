from jarvis.character.character_seeder import CharacterSeeder
from jarvis.character.trait_export import TraitExport
from tests.character.samples import trait
from tests.fakes.owner import owner


async def test_export_writes_one_line_per_trait(store, core, config, clock):
    await CharacterSeeder(store, core, owner(), config, clock).seed()
    await TraitExport(store, owner(), config, clock).run()
    path = config.paths.data_dir / "personality" / "traits.md"
    lines = [line for line in path.read_text().splitlines() if line.startswith("TR-")]
    assert len(lines) == 4
    assert lines[0].endswith(
        "| character | seed | 0.80 | 1 revision | Curious about mechanisms more than headlines."
    )
    assert await TraitExport(store, owner(), config, clock).run() == []


async def test_a_hand_edit_becomes_denis_edit_and_pins_the_trait(store, config, clock):
    taste = trait("TR-1", "taste_ideas", "I like one idea.", clock.t)
    await store.personality.upsert_traits([taste])
    export = TraitExport(store, owner(), config, clock)
    await export.run()
    path = config.paths.data_dir / "personality" / "traits.md"
    path.write_text(
        path.read_text().replace("| 0.50 | 0 revisions | I like one idea.",
                                 "| 0.70 | 0 revisions | I like arguments with one idea.")
    )
    [revision] = await export.run()
    assert (revision.op, revision.author) == ("denis_edit", "denis")
    assert (revision.old_text, revision.new_text) == ("I like one idea.",
                                                      "I like arguments with one idea.")
    assert (revision.old_strength, revision.new_strength) == (0.5, 0.7)
    [edited] = await store.personality.traits(["active"])
    assert (edited.text, edited.strength, edited.pinned, edited.origin) == (
        "I like arguments with one idea.",
        0.7,
        True,
        "denis_edit",
    )
    [version] = await store.personality.versions()
    assert (version.status, version.probe_scores) == ("active", {"gate": "owner"})
    assert "| 1 revision | I like arguments with one idea." in path.read_text()


async def test_trait_hash_and_block_cover_the_live_traits(config, clock):
    live = trait("TR-1", "taste_ideas", "I like one idea.", clock.t)
    candidate = trait("TR-2", "habit", "candidate direction", clock.t, stage="candidate")
    assert TraitExport.trait_hash([live]) == TraitExport.trait_hash([live, candidate])
    assert TraitExport.trait_hash([live]) != TraitExport.trait_hash(
        [live.model_copy(update={"text": "I like two ideas."})]
    )
    block = TraitExport.block([live, candidate], config.character, "Denis")
    assert block.splitlines() == [
        "## Who I am now",
        "- TR-1: I like one idea.",
        "Traits describe me; Denis's principles below describe what Denis wants and come first.",
    ]
