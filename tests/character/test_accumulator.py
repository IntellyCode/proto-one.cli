import json

import pytest

from jarvis.character.accumulator import Accumulator
from jarvis.character.character_seeder import CharacterSeeder
from jarvis.contracts import Prediction
from tests.character.conftest import AVERSION_PAGE, MEASUREMENT_PAGE, NEW_PAGE
from tests.character.samples import DAY, appraisal, bearing, seed_turns, trait, turn
from tests.fakes.owner import owner


async def seeds(store, core, config, clock):
    await CharacterSeeder(store, core, owner(), config, clock).seed()
    return await store.personality.traits(["seed"])


def shape(traits):
    return [(t.trait_id, t.text, t.strength, t.stage) for t in traits]


async def test_one_conversation_at_maximum_weight_changes_nothing(
    store, core, config, clock, topics
):
    before = await seeds(store, core, config, clock)
    rows = [
        appraisal(f"A-{n}", clock.t - n * 60.0, "C-1", 1.5,
                  bearing() + bearing("character", before[0].trait_id), signal_ids=[])
        for n in range(6)
    ]
    await store.personality.append_appraisals(rows)
    due = await Accumulator(store, owner(), config, clock, topics).run()
    assert due == []
    assert shape(await store.personality.traits(["seed"])) == shape(before)
    [candidate] = await store.personality.traits(["candidate"])
    assert candidate.pressure == pytest.approx(1.5)
    assert candidate.n_sessions == 1


async def test_three_conversations_over_eight_days_make_a_taste_due(
    store, core, config, clock, topics
):
    await seeds(store, core, config, clock)
    rows = [
        appraisal("A-1", clock.t - 8 * DAY, "C-1", 0.75, bearing()),
        appraisal("A-2", clock.t - 8 * DAY + 60, "C-1", 0.75, bearing()),
        appraisal("A-3", clock.t - 4 * DAY, "C-2", 0.5, bearing(), salience=2),
        appraisal("A-4", clock.t - 4 * DAY + 60, "C-2", 0.5, bearing(), salience=2),
        appraisal("A-5", clock.t, "C-3", 0.5, bearing(), salience=2),
    ]
    await store.personality.append_appraisals(rows)
    due = await Accumulator(store, owner(), config, clock, topics).run()
    [candidate] = await store.personality.traits(["candidate"])
    assert due == [candidate.trait_id]
    assert round(candidate.pressure, 1) == 2.7
    assert (candidate.family, candidate.n_sessions) == ("taste_ideas", 3)
    assert candidate.appraisal_ids == ["A-1", "A-2", "A-3", "A-4", "A-5"]
    assert json.loads(await store.kv.get("character.due")) == due


async def test_owner_praise_alone_moves_no_character_trait(store, core, config, clock, topics):
    before = await seeds(store, core, config, clock)
    target = before[0].trait_id
    rows = [
        appraisal(f"A-{n}", clock.t - 4 * n * DAY, f"C-{n}", 1.5, bearing("character", target),
                  signal_ids=[f"T-{n}:praise"])
        for n in range(10)
    ]
    await store.personality.append_appraisals(rows)
    assert await Accumulator(store, owner(), config, clock, topics).run() == []
    after = {t.trait_id: t for t in await store.personality.traits(["seed"])}
    assert after[target].pressure == 0.0
    assert shape(after.values()) == shape(before)


async def test_owner_share_in_a_taste_is_capped_by_own_pressure(store, config, clock, topics):
    taste = trait("TR-1", "taste_ideas", "I like one idea.", clock.t - 30 * DAY)
    await store.personality.upsert_traits([taste])
    rows = [
        appraisal("A-1", clock.t, "C-1", 1.0, bearing("taste_ideas", "TR-1")),
        appraisal("A-2", clock.t, "C-2", 1.5, bearing("taste_ideas", "TR-1"),
                  signal_ids=["T-1:praise"]),
    ]
    await store.personality.append_appraisals(rows)
    await Accumulator(store, owner(), config, clock, topics).run()
    [counted] = await store.personality.traits(["active"])
    assert counted.pressure == pytest.approx(1.0 + 0.3 / 0.7 * 1.0)


async def test_strength_decays_without_support_and_a_weak_trait_fades(store, config, clock, topics):
    weak = trait("TR-1", "habit", "I open with the answer.", clock.t - 60 * DAY, strength=0.26)
    await store.personality.upsert_traits([weak])
    accumulator = Accumulator(store, owner(), config, clock, topics)
    await accumulator.run()
    clock.advance(10)
    await accumulator.run()
    [faded] = await store.personality.traits(["fading"])
    assert faded.strength == pytest.approx(0.26 * 2 ** (-10 / 45))
    [revision] = await store.personality.revisions("TR-1")
    assert (revision.op, revision.author) == ("fade", "personality:nightly")
    [version] = await store.personality.versions()
    assert (version.status, version.probe_scores) == ("active", {"gate": "decay"})
    assert version.rev_ids == [revision.rev_id]


async def test_humour_that_lands_makes_a_humour_lands_candidate_due(store, config, clock, topics):
    for conversation in ("C-1", "C-2"):
        turns = []
        for n in range(2):
            start = clock.t - DAY + (10 * n + (0 if conversation == "C-1" else 100))
            turns.append(turn(f"T-{conversation}-{n}", conversation, start, "0.3 basis points.",
                              speaker="assistant", humour_types=["deadpan_number"]))
        await seed_turns(store, turns)
        for record in turns:
            await store.personality.label_attempts(record.turn_id, "landed")
    due = await Accumulator(store, owner(), config, clock, topics).run()
    [candidate] = await store.personality.traits(["candidate"])
    assert (candidate.family, candidate.scope_tags) == ("humour_lands", ["deadpan_number"])
    assert (candidate.attempts, candidate.landed) == (4, 4)
    assert due == [candidate.trait_id]
    humour = json.loads(await store.kv.get("character.humour"))
    assert humour["deadpan_number"]["mean"] == pytest.approx(5 / 6)


async def test_learning_progress_makes_an_interest_candidate_due(store, config, clock, topics):
    outcomes = ["miss"] * 10 + ["hit"] * 10
    for n, outcome in enumerate(outcomes):
        ts = clock.t - (len(outcomes) - n) * 3600.0
        await store.personality.append_prediction(
            Prediction(prediction_id=f"PR-{n}", ts=ts, topic="index construction",
                       source_ref=MEASUREMENT_PAGE, text="It lists models.", outcome=outcome,
                       evidence_quote="q", graded_ts=ts, quote_verified=True)
        )
    due = await Accumulator(store, owner(), config, clock, topics).run()
    [candidate] = await store.personality.traits(["candidate"])
    assert (candidate.family, candidate.scope_tags) == ("interest", ["Measurement"])
    assert candidate.lp_score == 1.0
    assert due == [candidate.trait_id]
    assert json.loads(await store.kv.get("character.lp")) == {"Measurement": 1.0}


async def test_a_topic_below_twenty_predictions_gets_no_score(store, config, clock, topics):
    for n in range(19):
        ts = clock.t - (19 - n) * 3600.0
        await store.personality.append_prediction(
            Prediction(prediction_id=f"PR-{n}", ts=ts, topic="aversion",
                       source_ref=AVERSION_PAGE, text="It runs a lab experiment.",
                       outcome="hit", evidence_quote="q", graded_ts=ts, quote_verified=True)
        )
    await Accumulator(store, owner(), config, clock, topics).run()
    assert json.loads(await store.kv.get("character.lp")) == {}
    assert await store.personality.traits(["candidate"]) == []


async def test_a_page_with_a_new_category_scores_under_it(store, config, clock, topics):
    for n in range(20):
        ts = clock.t - (20 - n) * 3600.0
        await store.personality.append_prediction(
            Prediction(prediction_id=f"PR-{n}", ts=ts, topic="anything",
                       source_ref=NEW_PAGE, text="It starts a new area.", outcome="hit",
                       evidence_quote="q", graded_ts=ts, quote_verified=True)
        )
    await Accumulator(store, owner(), config, clock, topics).run()
    assert json.loads(await store.kv.get("character.lp")) == {"Brand New": 0.0}


async def test_a_prediction_without_a_page_takes_the_nearest_category(
    store, config, clock, topics
):
    for n in range(20):
        ts = clock.t - (20 - n) * 3600.0
        await store.personality.append_prediction(
            Prediction(prediction_id=f"PR-{n}", ts=ts, topic="measurement " * 40,
                       source_ref="H-1", text="It measures ambiguity.", outcome="hit",
                       evidence_quote="q", graded_ts=ts, quote_verified=True)
        )
    await Accumulator(store, owner(), config, clock, topics).run()
    assert json.loads(await store.kv.get("character.lp")) == {"Measurement": 0.0}
