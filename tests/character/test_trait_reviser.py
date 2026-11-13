from jarvis.character.candidate_decision import CandidateDecision
from jarvis.character.trait_reviser import ADOPT_STRENGTH, DAY_S, TraitReviser
from tests.character.samples import trait


def decision(op: str, text: str | None = "I open with the answer.", **fields) -> CandidateDecision:
    return CandidateDecision(
        trait_id="TR-1",
        recognise="like",
        op=op,
        text=text,
        reason="A-1 shows it.",
        **fields,
    )


def reviser(config) -> TraitReviser:
    return TraitReviser(config.character, config.claude.roles)


def binding(reviser: TraitReviser, now: float = 0.0):
    return lambda before, changed, op: reviser.row(
        before, changed, op, "A-1 shows it.", "sonnet", "medium", "J-1", "PV-1", "hash", now
    )


def test_an_adopt_sets_the_trait_at_half_strength(config):
    source = trait("TR-1", "habit", "old words", 0.0, stage="candidate")
    rows, changed = reviser(config).apply(
        source, decision("adopt"), {}, binding(reviser(config)), 0.0
    )
    [adopted] = changed.values()
    assert (adopted.text, adopted.strength, adopted.stage) == (
        "I open with the answer.", ADOPT_STRENGTH, "active",
    )
    assert [row.op for row in rows] == ["create", "adopt"]


def test_a_weaken_holds_a_seed_at_its_floor(config):
    seed = trait("TR-1", "character", "words", 0.0, stage="seed", strength=0.55)
    _, changed = reviser(config).apply(
        seed, decision("weaken", text=None), {}, binding(reviser(config)), 0.0
    )
    assert changed["TR-1"].strength == config.character.stages["seed_floor"]


def test_a_merge_moves_the_text_to_the_target_and_retires_the_source(config):
    source = trait("TR-1", "habit", "source words", 0.0)
    target = trait("TR-2", "habit", "target words", 0.0)
    merge = decision("merge", text="merged words", target_id="TR-2")
    rows, changed = reviser(config).apply(
        source, merge, {"TR-2": target}, binding(reviser(config)), 0.0
    )
    assert changed["TR-1"].stage == "retired"
    assert changed["TR-2"].text == "merged words"
    assert rows[0].trait_id == "TR-2" and rows[0].parent_ids == ["TR-1"]


def test_a_split_creates_a_second_active_trait(config):
    source = trait("TR-1", "habit", "one trait", 0.0)
    split = decision("split", text="first trait", split_text="second trait")
    rows, changed = reviser(config).apply(
        source, split, {}, binding(reviser(config)), 0.0
    )
    assert len(changed) == 2
    [second] = [item for trait_id, item in changed.items() if trait_id != "TR-1"]
    assert (second.text, second.stage, second.strength) == (
        "second trait", "active", ADOPT_STRENGTH,
    )
    assert [row.op for row in rows] == ["split", "create"]


def test_row_records_the_change_and_its_appraisals(config):
    before = trait("TR-1", "habit", "old words", 0.0, appraisal_ids=["A-1"], counter_ids=["A-2"])
    after = before.model_copy(update={"text": "new words", "strength": 0.7, "version": 2})
    row = reviser(config).row(
        before, after, "reword", "A-1 shows it.", "sonnet", "medium", "J-1", "PV-1", "hash", 0.0
    )
    assert (row.trait_id, row.op, row.author, row.version) == (
        "TR-1", "reword", "personality:weekly", 2,
    )
    assert row.appraisal_ids == ["A-1", "A-2"]
    assert (row.old_text, row.new_text) == ("old words", "new words")


def test_revert_undoes_the_row(config):
    before = trait("TR-1", "habit", "old words", 0.0)
    after = before.model_copy(update={"text": "new words", "version": 2})
    reviser_instance = reviser(config)
    row = reviser_instance.row(
        before, after, "reword", "A-1.", "sonnet", "medium", "J-1", "PV-1", "hash", 0.0
    )
    revert = reviser_instance.revert(row, "Commitment 2 conflicts", "PV-2", "hash2", 5.0)
    assert (revert.op, revert.author, revert.model, revert.effort) == (
        "revert", "personality:verify", config.claude.roles["verifier"], "low",
    )
    assert (revert.old_text, revert.new_text) == ("new words", "old words")
    assert revert.parent_ids == [row.rev_id]


def test_cooldown_uses_the_family_days(config):
    habit = trait("TR-1", "habit", "words", 0.0)
    character = trait("TR-2", "character", "words", 0.0)
    now = 1_000.0
    assert reviser(config).cooldown(habit, now).cooldown_until == now + 14 * DAY_S
    assert reviser(config).cooldown(character, now).cooldown_until == now + 42 * DAY_S


def test_cooldown_of_another_family_uses_the_default(config):
    voice = trait("TR-1", "voice", "words", 0.0)
    assert reviser(config).cooldown(voice, 0.0).cooldown_until == 14 * DAY_S
