import json

import pytest

from jarvis.character.accumulator import Accumulator
from jarvis.character.character_pass import CharacterPass
from jarvis.character.character_seeder import CharacterSeeder
from jarvis.sleep.sentence_checker import SentenceCheck
from jarvis.workers.escalation_result import EscalationResult
from tests.character.samples import DAY, add_items, appraisal, bearing, reply, trait
from tests.fakes.owner import owner

T07 = (
    "I am drawn to arguments where one assumption explains several results; long lists of "
    "robustness checks bore me."
)


class StubConsistency:
    """Stand-in for `ConsistencyCheck`: four copies of one pair and a fixed agreement."""

    def __init__(self, agreement: int):
        self.agreement_value = agreement
        self.predicted: list = []
        self.items: list = []

    async def pairs(self):
        """Returns the first two items as four held-out pairs."""
        a, b = self.items[:2]
        return [(a, b)] * 4

    async def agreement(self, pairs, predicted, job_id):
        """Records `predicted` and returns the fixed agreement."""
        self.predicted.append(predicted)
        return self.agreement_value


class Escalations:
    """Stand-in for `WorkerPool.escalate` that answers every request with `answer` as JSON."""

    def __init__(self, answer: dict):
        self.answer = answer
        self.requests = []

    async def __call__(self, request):
        """Records `request` and returns the scripted answer."""
        self.requests.append(request)
        return EscalationResult(
            escalation_id=request.escalation_id, answer=json.dumps(self.answer), cost_usd=0.4
        )


def decision(trait_id: str, op: str, text: str | None = None, **fields) -> dict:
    return {"trait_id": trait_id, "recognise": "like", "op": op, "text": text,
            "reason": f"A-1 shows it: {op}.", **fields}


def verdicts(*supported: bool) -> dict:
    return {"verdicts": [{"index": n, "supported": ok, "evidence": "Commitment 2 conflicts"}
                         for n, ok in enumerate(supported)]}


@pytest.fixture
def consistency() -> StubConsistency:
    return StubConsistency(4)


@pytest.fixture
def escalations() -> Escalations:
    return Escalations(decision("x", "strengthen", reason="Opus: A-1 and A-2 agree."))


@pytest.fixture
def weekly(store, gateway, prompts, core, config, clock, consistency, escalations):
    return CharacterPass(
        store, gateway, prompts, core, escalations,
        SentenceCheck(gateway, prompts, config.character.verify_budget_usd),
        consistency, owner(), config, clock,
    )


async def due(store, *traits):
    await store.personality.upsert_traits(list(traits))
    await store.kv.set("character.due", json.dumps([t.trait_id for t in traits]))


async def all_revisions(store, *trait_ids):
    return [r for trait_id in trait_ids for r in await store.personality.revisions(trait_id)]


async def test_the_worked_example_adopts_a_taste_at_half_strength(
    weekly, store, gateway, core, config, clock, consistency, topics
):
    await CharacterSeeder(store, core, owner(), config, clock).seed()
    consistency.items = await add_items(store, ["Item one.", "Item two."])
    await store.personality.append_appraisals([
        appraisal("A-1", clock.t - 8 * DAY, "C-1", 0.75, bearing()),
        appraisal("A-2", clock.t - 8 * DAY + 60, "C-1", 0.75, bearing()),
        appraisal("A-3", clock.t - 4 * DAY, "C-2", 0.5, bearing(), salience=2),
        appraisal("A-4", clock.t - 4 * DAY + 60, "C-2", 0.5, bearing(), salience=2),
        appraisal("A-5", clock.t, "C-3", 0.5, bearing(), salience=2),
    ])
    [candidate_id] = await Accumulator(store, owner(), config, clock, topics).run()
    predictions = {"P1": "A", "P2": "A", "P3": "B", "P4": "A"}
    gateway.script("personality", reply(decision(candidate_id, "adopt", T07,
                                                 predictions=predictions)))
    gateway.script("verifier", reply(verdicts(True)))
    version, activation = await weekly.run()
    a, b = consistency.items
    assert consistency.predicted == [[a.id, a.id, b.id, a.id]]
    assert (version.version_id, version.status) == ("PV-2", "shadow")
    [adopted] = activation
    assert (adopted.trait_id, adopted.text, adopted.strength, adopted.stage) == (
        candidate_id, T07, 0.5, "active"
    )
    rows = await store.personality.revisions(candidate_id)
    assert [r.op for r in rows] == ["create", "adopt"]
    assert {r.personality_version for r in rows} == {"PV-2"}
    assert rows[0].appraisal_ids == ["A-1", "A-2", "A-3", "A-4", "A-5"]
    assert rows[0].reason == "A-1 shows it: adopt."
    assert sorted(version.rev_ids) == sorted(r.rev_id for r in rows)
    [still] = await store.personality.traits(["candidate"])
    assert still.trait_id == candidate_id
    prompt = gateway.sessions[0].prompts[0]
    assert "## Commitments" in prompt and "[A-1]" in prompt and "Held-out pair [P4]" in prompt
    assert [(o["role"], o["max_budget_usd"]) for o in gateway.opens] == [
        ("personality", config.character.weekly_budget_usd),
        ("verifier", config.character.verify_budget_usd),
    ]


async def test_a_failed_consistency_check_declines_the_new_trait(
    weekly, store, gateway, clock, consistency
):
    consistency.agreement_value = 2
    consistency.items = await add_items(store, ["Item one.", "Item two."])
    candidate = trait("TR-9", "taste_ideas", "toward one idea", clock.t, stage="candidate",
                      strength=0.0, pressure=3.0)
    await due(store, candidate)
    gateway.script("personality", reply(decision("TR-9", "adopt", "I like one idea.")))
    version, activation = await weekly.run()
    [row] = await store.personality.revisions("TR-9")
    assert row.op == "decline"
    assert row.reason.startswith("Consistency: 2 of 4")
    assert (version.status, activation) == ("held", [])


async def test_a_third_revision_in_one_week_is_declined_by_pressure_rank(
    weekly, store, gateway, clock
):
    traits = [
        trait(f"TR-{n}", "taste_writing", f"I admire prose number {n}.", clock.t, pressure=p)
        for n, p in ((1, 1.0), (2, 3.0), (3, 2.0))
    ]
    await due(store, *traits)
    gateway.script(
        "personality",
        *[reply(decision(f"TR-{n}", "reword", f"I admire style {n}.")) for n in (2, 3, 1)],
    )
    gateway.script("verifier", reply(verdicts(True, True)))
    version, activation = await weekly.run()
    ops = {r.trait_id: r.op for r in await all_revisions(store, "TR-1", "TR-2", "TR-3")}
    assert ops == {"TR-2": "reword", "TR-3": "reword", "TR-1": "decline"}
    [declined] = await store.personality.revisions("TR-1")
    assert declined.reason.startswith("Rate limit")
    assert sorted(t.trait_id for t in activation) == ["TR-2", "TR-3"]
    assert version.status == "shadow"


async def test_a_verify_failure_writes_a_revert(weekly, store, gateway, clock):
    await due(store, trait("TR-1", "habit", "I open with the answer.", clock.t, pressure=3.0))
    gateway.script("personality", reply(decision("TR-1", "reword", "I open with a question.")))
    gateway.script("verifier", reply(verdicts(False)))
    version, activation = await weekly.run()
    rows = await store.personality.revisions("TR-1")
    assert [(r.op, r.author) for r in rows] == [
        ("reword", "personality:weekly"),
        ("revert", "personality:verify"),
    ]
    assert rows[1].reason == "Verify: Commitment 2 conflicts"
    assert (rows[1].old_text, rows[1].new_text) == ("I open with a question.",
                                                    "I open with the answer.")
    assert rows[1].parent_ids == [rows[0].rev_id]
    assert (version.status, activation) == ("held", [])
    [kept] = await store.personality.traits(["active"])
    assert kept.text == "I open with the answer."


async def test_a_character_change_escalates_to_opus(
    weekly, store, gateway, core, config, clock, escalations
):
    await CharacterSeeder(store, core, owner(), config, clock).seed()
    seed = (await store.personality.traits(["seed"]))[0].model_copy(update={"pressure": 4.5})
    await due(store, seed)
    gateway.script("personality", reply(decision(seed.trait_id, "strengthen")))
    gateway.script("verifier", reply(verdicts(True)))
    version, [stronger] = await weekly.run()
    [request] = escalations.requests
    assert (request.origin_role, request.effort) == ("personality", "high")
    assert seed.text in request.evidence
    assert stronger.strength == pytest.approx(1.0)
    [row] = [r for r in await store.personality.revisions(seed.trait_id) if r.op == "strengthen"]
    assert (row.model, row.effort, row.run_id) == ("opus", "high", request.escalation_id)
    assert row.reason == "Opus: A-1 and A-2 agree."


async def test_a_merge_never_retires_a_seed(
    weekly, store, gateway, core, config, clock, escalations
):
    await CharacterSeeder(store, core, owner(), config, clock).seed()
    seed = (await store.personality.traits(["seed"]))[0].model_copy(update={"pressure": 4.5})
    await store.personality.upsert_traits(
        [trait("TR-T", "character", "I like hard questions.", clock.t)]
    )
    await due(store, seed)
    merge = decision(seed.trait_id, "merge", "I like hard mechanisms.", target_id="TR-T")
    escalations.answer = merge
    gateway.script("personality", reply(merge))
    version, activation = await weekly.run()
    [row] = [r for r in await store.personality.revisions(seed.trait_id) if r.op != "create"]
    assert row.op == "decline"
    assert row.reason.startswith("A merge retires its source")
    assert (version.status, activation) == ("held", [])
    assert seed.trait_id in {t.trait_id for t in await store.personality.traits(["seed"])}


LONG_TRAIT = " ".join(f"word{n}" for n in range(1, 41))
LONG_EXAMPLE = " ".join(f"example{n}" for n in range(1, 31))


async def test_a_long_trait_text_is_accepted(weekly, store, gateway, clock):
    await due(store, trait("TR-1", "habit", "I open with the answer.", clock.t, pressure=3.0))
    gateway.script("personality", reply(decision("TR-1", "reword", LONG_TRAIT)))
    gateway.script("verifier", reply(verdicts(True)))
    version, [changed] = await weekly.run()
    assert changed.text == LONG_TRAIT
    [row] = [r for r in await store.personality.revisions("TR-1") if r.op == "reword"]
    assert row.new_text == LONG_TRAIT
    assert version.status == "shadow"


async def test_a_long_example_is_kept(weekly, store, gateway, clock):
    await due(store, trait("TR-1", "habit", "I open with the answer.", clock.t, pressure=3.0))
    gateway.script(
        "personality",
        reply(decision("TR-1", "reword", "I open with a question.", example=LONG_EXAMPLE)),
    )
    gateway.script("verifier", reply(verdicts(True)))
    version, [changed] = await weekly.run()
    assert changed.example == LONG_EXAMPLE
    assert version.status == "shadow"


async def test_a_declined_candidate_starts_its_cooldown(weekly, store, gateway, config, clock):
    await due(store, trait("TR-1", "habit", "I open with the answer.", clock.t, pressure=3.0))
    gateway.script("personality", reply(decision("TR-1", "decline", reason="Too thin: A-1.")))
    version, _ = await weekly.run()
    [row] = await store.personality.revisions("TR-1")
    assert (row.op, row.reason) == ("decline", "Too thin: A-1.")
    [cooled] = await store.personality.traits(["active"])
    assert cooled.cooldown_until == pytest.approx(clock.t + 14 * DAY)
    assert version.status == "held"
