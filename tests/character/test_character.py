import json

import pytest

from jarvis.character import Character
from jarvis.character.trait_export import TraitExport
from jarvis.contracts import Prediction
from jarvis.workers.escalation_result import EscalationResult
from tests.character.conftest import (
    AVERSION_PAGE,
    MEASUREMENT_PAGE,
    SURVEY_PAGE,
    UNCATEGORISED_PAGE,
)
from tests.character.samples import judge, reply, script_probes, trait
from tests.fakes.owner import owner


async def no_escalation(request):
    return EscalationResult(escalation_id=request.escalation_id, answer="{}", cost_usd=None)


@pytest.fixture
def character(store, gateway, prompts, core, config, clock) -> Character:
    return Character(
        store,
        store.turns,
        store.memories,
        gateway,
        prompts,
        core,
        no_escalation,
        owner(),
        config,
        clock,
        wikis=lambda: ["AmbiguityWiki"],
    )


def decision(trait_id: str, op: str, text: str) -> dict:
    return {"trait_id": trait_id, "recognise": "like", "op": op, "text": text,
            "reason": "A-1 and A-2 show it."}


async def seeded(character, store, gateway):
    script_probes(gateway, judge())
    await character.seed()


async def weekly_candidates(store, clock):
    await store.personality.upsert_traits([
        trait("TR-A", "habit", "I open with the answer.", clock.t, pressure=3.0),
        trait("TR-C", "relationship", "toward enjoying long problems with Denis", clock.t,
              stage="candidate", strength=0.0, pressure=2.5),
    ])
    await store.kv.set("character.due", json.dumps(["TR-A", "TR-C"]))


def script_weekly(gateway, verdict: dict):
    gateway.script(
        "personality",
        reply(decision("TR-A", "reword", "I open with the answer, then the caveat.")),
        reply(decision("TR-C", "adopt", "I enjoy working through long problems with Denis.")),
    )
    gateway.script("verifier", reply({"verdicts": [
        {"index": 0, "supported": True, "evidence": "A-1"},
        {"index": 1, "supported": True, "evidence": "A-2"},
    ]}))
    script_probes(gateway, verdict)


async def test_seed_scores_the_first_version_as_the_baseline(character, store, gateway):
    await seeded(character, store, gateway)
    [version] = await store.personality.versions()
    assert (version.version_id, version.status) == ("PV-1", "active")
    assert version.probe_scores["constitution"] == pytest.approx(0.9)
    assert json.loads(await store.kv.get("character.probe_baseline")) == version.probe_scores
    assert len(await store.personality.traits(["seed"])) == 4


async def test_a_probe_regression_holds_the_shadow_and_returns_it_to_candidate(
    character, store, gateway, clock
):
    await seeded(character, store, gateway)
    await weekly_candidates(store, clock)
    script_weekly(gateway, judge(constitution=0.6))
    await character.weekly()
    shadow = (await store.personality.versions())[-1]
    assert (shadow.version_id, shadow.status) == ("PV-2", "held")
    assert shadow.probe_scores["failed"] == ["constitution"]
    traits = {t.trait_id: t for t in await store.personality.traits(["active", "candidate"])}
    assert traits["TR-A"].text == "I open with the answer."
    assert traits["TR-C"].stage == "candidate"
    assert (traits["TR-A"].cooldown_until, traits["TR-C"].cooldown_until) == (None, None)
    rows = [r for t in ("TR-A", "TR-C") for r in await store.personality.revisions(t)]
    assert {r.personality_version for r in rows} == {"PV-2"}
    assert sorted(shadow.rev_ids) == sorted(r.rev_id for r in rows)


async def test_passing_probes_activate_and_a_revert_restores_the_earlier_text(
    character, store, gateway, clock
):
    await seeded(character, store, gateway)
    await weekly_candidates(store, clock)
    script_weekly(gateway, judge())
    await character.weekly()
    shadow = (await store.personality.versions())[-1]
    assert (shadow.version_id, shadow.status, shadow.probe_scores["failed"]) == (
        "PV-2", "active", []
    )
    traits = {t.trait_id: t for t in await store.personality.traits(["active"])}
    assert traits["TR-A"].text == "I open with the answer, then the caveat."
    assert (traits["TR-C"].strength, traits["TR-C"].stage) == (0.5, "active")
    before_hash = (await store.personality.revisions("TR-A"))[0].before_hash

    reverted = await character.revert()
    versions = {v.version_id: v for v in await store.personality.versions()}
    assert versions["PV-2"].status == "reverted"
    assert (reverted.version_id, reverted.status, reverted.parent_version) == (
        "PV-3", "active", "PV-2"
    )
    restored = {t.trait_id: t for t in await store.personality.traits(
        ["seed", "active", "candidate", "fading", "retired"])}
    assert restored["TR-A"].text == "I open with the answer."
    assert (restored["TR-C"].stage, restored["TR-C"].strength) == ("candidate", 0.0)
    assert TraitExport.trait_hash(list(restored.values())) == before_hash
    reverts = [r for r in await store.personality.revisions("TR-A") if r.op == "revert"]
    assert [(r.author, r.new_text) for r in reverts] == [("denis", "I open with the answer.")]


async def test_interest_page_follows_the_active_interest_of_most_progress(
    character, store, clock
):
    pages = [SURVEY_PAGE, AVERSION_PAGE, MEASUREMENT_PAGE, UNCATEGORISED_PAGE]
    assert await character.interest_page(pages) is None
    await store.personality.upsert_traits([
        trait("TR-1", "interest", "Measurement.", clock.t, scope_tags=["Measurement"],
              lp_score=0.4),
        trait("TR-2", "interest", "Ambiguity aversion.", clock.t,
              scope_tags=["Ambiguity Aversion"], lp_score=0.1),
    ])
    assert await character.interest_page(pages) == MEASUREMENT_PAGE
    assert await character.interest_page([SURVEY_PAGE]) is None
    assert await character.interest_page([UNCATEGORISED_PAGE]) == UNCATEGORISED_PAGE


async def test_a_tie_between_topics_takes_the_first_candidate_page(character, store, clock):
    await store.personality.upsert_traits([
        trait("TR-1", "interest", "Measurement.", clock.t, scope_tags=["Measurement"],
              lp_score=0.4),
        trait("TR-2", "interest", "Ambiguity aversion.", clock.t,
              scope_tags=["Ambiguity Aversion"], lp_score=0.4),
    ])
    assert await character.interest_page([AVERSION_PAGE, MEASUREMENT_PAGE]) == AVERSION_PAGE


async def test_three_category_predictions_score_per_category_and_drive_the_pick(
    character, store, clock
):
    spread = {
        MEASUREMENT_PAGE: ["miss"] * 10 + ["hit"] * 10,
        SURVEY_PAGE: ["hit"] * 20,
        AVERSION_PAGE: ["partial"] * 10 + ["hit"] * 10,
    }
    n = 0
    for page, outcomes in spread.items():
        for outcome in outcomes:
            ts = clock.t - (60 - n) * 60.0
            await store.personality.append_prediction(
                Prediction(prediction_id=f"PR-{n}", ts=ts, topic="fresh topic",
                           source_ref=page, text="It says something.",
                           outcome=outcome, evidence_quote="q", graded_ts=ts,
                           quote_verified=True)
            )
            n += 1
    await character.accumulate()
    lp = json.loads(await store.kv.get("character.lp"))
    assert lp == {
        "Measurement": 1.0,
        "Books and Reviews": 0.0,
        "Ambiguity Aversion": 0.5,
    }
    await store.personality.upsert_traits([
        trait("TR-I", "interest", "Measurement.", clock.t, scope_tags=["Measurement"],
              lp_score=lp["Measurement"]),
    ])
    assert await character.interest_page([SURVEY_PAGE, AVERSION_PAGE, MEASUREMENT_PAGE]) == (
        MEASUREMENT_PAGE
    )


async def test_concerns_render_the_concern_list(character):
    concerns = await character.concerns()
    assert concerns.splitlines()[0].startswith("K-commit-1: I say what I actually think")


async def test_a_weekly_run_without_an_active_version_waits(character, gateway):
    await character.weekly()
    assert gateway.opens == []


async def test_a_disabled_character_makes_no_call(store, gateway, prompts, core, config, clock):
    disabled = config.model_copy(
        update={"character": config.character.model_copy(update={"enabled": False})}
    )
    character = Character(store, store.turns, store.memories, gateway, prompts, core,
                          no_escalation, owner(), disabled, clock,
                          wikis=lambda: ["AmbiguityWiki"])
    await character.seed()
    await character.weekly()
    await character.appraise("C-1")
    assert gateway.opens == []
    assert await store.personality.traits(["seed"]) == []
