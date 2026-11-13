from jarvis.character.candidate_prompts import CandidatePrompts
from jarvis.contracts import TraitRevision
from tests.character.samples import add_items, appraisal, bearing, trait
from tests.fakes.owner import owner


def make(store, core, config) -> CandidatePrompts:
    return CandidatePrompts(store, core, config.character, owner())


def revision() -> TraitRevision:
    return TraitRevision(
        rev_id="RV-1",
        trait_id="TR-1",
        version=1,
        op="reword",
        author="personality:weekly",
        model="sonnet",
        effort="medium",
        reason="A-1 shows it.",
        old_text="old words",
        new_text="new words",
        old_strength=0.5,
        new_strength=0.5,
        personality_version="PV-1",
        before_hash="hash",
        ts=0.0,
        run_id="J-1",
    )


async def test_the_header_carries_the_constitution_and_every_live_trait(store, core, config):
    render = make(store, core, config)
    traits = {
        "TR-1": trait("TR-1", "habit", "I open with the answer.", 0.0),
        "TR-2": trait("TR-2", "habit", "I retired this one.", 0.0, stage="retired"),
    }
    text = await render.header(traits)
    assert "Constitution, fixed" in text
    assert "I open with the answer." in text
    assert "I retired this one." not in text


async def test_a_candidate_block_carries_its_appraisal_and_history(store, core, config):
    render = make(store, core, config)
    appraisals = {"A-1": appraisal("A-1", 0.0, "C-1", 0.75, bearing())}
    trait_with_record = trait(
        "TR-1", "habit", "I open with the answer.", 0.0, appraisal_ids=["A-1"]
    )
    text = render.candidate(trait_with_record, appraisals, [revision()], [])
    assert "[A-1]" in text
    assert "A-1 shows it." in text
    assert "Pressure +0.00" in text


async def test_a_new_duel_trait_carries_the_held_out_pairs(store, core, config):
    render = make(store, core, config)
    first, second = await add_items(store, ["Item one.", "Item two."])
    candidate = trait("TR-9", "taste_ideas", "toward one idea", 0.0, stage="candidate")
    text = render.candidate(candidate, {}, [], [(first, second)])
    assert "Held-out pair [P1]" in text
    assert "A: Item one." in text
    assert "B: Item two." in text


def test_appraisal_lines_skip_an_unknown_id(store, core, config):
    render = make(store, core, config)
    assert render.appraisal_lines(["A-missing"], {}) == []
