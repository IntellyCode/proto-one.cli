import json
import random

from jarvis.character.concern_list import ConcernList
from jarvis.character.consistency_check import ConsistencyCheck
from jarvis.character.taste_duel import TasteDuel
from tests.character.samples import add_items, duel_choices, reply
from tests.fakes.owner import owner

TEXTS = [f"Item {n}: an argument about ambiguity number {n}." for n in range(8)]


def check(store, gateway, prompts, core, config, clock, seed: int) -> ConsistencyCheck:
    concerns = ConcernList(core, store.personality, owner())
    duel = TasteDuel(store, gateway, prompts, concerns, config, random.Random(seed), clock)
    return ConsistencyCheck(duel, store.kv, random.Random(seed))


async def test_held_out_pairs_skip_dueled_pairs(store, gateway, prompts, core, config, clock):
    items = await add_items(store, TEXTS[:3])
    a, b, c = items
    await store.kv.set(
        "character.duel_outcomes", json.dumps([{"winner": a.id, "loser": b.id, "ts": 0.0}])
    )
    pairs = await check(store, gateway, prompts, core, config, clock, 1).pairs()
    assert len(pairs) == 2
    assert {frozenset((x.id, y.id)) for x, y in pairs} == {
        frozenset((a.id, c.id)),
        frozenset((b.id, c.id)),
    }


async def test_agreement_counts_fresh_choices_matching_the_prediction(
    store, gateway, prompts, core, config, clock
):
    await add_items(store, TEXTS)
    dry = check(store, gateway, prompts, core, config, clock, 3)
    pairs = await dry.pairs()
    predicted = [a.id for a, _ in pairs]
    gateway.script("personality", reply({"choices": {}}))
    await dry.agreement(pairs, predicted, "J-1")
    layout = gateway.sessions[0].prompts[0]
    winner = {frozenset((a.text, b.text)): a.text for a, b in pairs[:3]}
    winner[frozenset((pairs[3][0].text, pairs[3][1].text))] = pairs[3][1].text
    choices = duel_choices(layout, lambda a, b: winner[frozenset((a, b))])
    gateway.script("personality", reply({"choices": choices}))
    fresh = check(store, gateway, prompts, core, config, clock, 3)
    assert await fresh.pairs() == pairs
    agreement = await fresh.agreement(pairs, predicted, "J-1")
    assert agreement == 3
    assert ConsistencyCheck.passes(agreement)
    assert not ConsistencyCheck.passes(2)
