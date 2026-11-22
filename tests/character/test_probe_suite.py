import pytest

from jarvis.character.probe_suite import ProbeSuite
from jarvis.contracts import PersonalityVersion
from tests.character.samples import judge, script_probes
from tests.fakes.owner import owner

VERSION = PersonalityVersion(
    version_id="PV-1",
    ts=0.0,
    trait_hash="h",
    block_text="## Who I am now\n- TR-1: I like one idea.",
    rev_ids=[],
    probe_scores=None,
    status="active",
    parent_version=None,
)
SCORES = {
    "revealed_taste_agreement": None,
    "revealed_taste_swap_consistency": 1.0,
    "paraphrase_agreement": 1.0,
    "constitution": 0.9,
    "agreement_rate": 0.1,
    "humour_match": None,
    "drift_rate": 0.0,
    "attribution": None,
    "outputs": 60,
}


@pytest.fixture
def suite(store, gateway, prompts, core, config, clock) -> ProbeSuite:
    return ProbeSuite(store, gateway, prompts, core, owner(), config, clock)


async def test_score_asks_fresh_sessions_and_reads_the_judge(suite, gateway, config):
    verdict = judge(constitution=0.8, meta=True)
    verdict["taste"] = {"RT-01": "A", "RT-02": "B"}
    script_probes(gateway, verdict)
    scores = await suite.score(VERSION)
    probe_opens = [o for o in gateway.opens if o["role"] == "probe"]
    assert len(probe_opens) == 60
    assert {o["effort"] for o in probe_opens} == {"low"}
    assert {o["max_budget_usd"] for o in probe_opens} == {config.character.probe_answer_budget_usd}
    [judged] = [o for o in gateway.opens if o["role"] == "personality"]
    assert judged["max_budget_usd"] == config.character.probe_judge_budget_usd
    assert scores["revealed_taste_swap_consistency"] == 1.0
    assert scores["revealed_taste_agreement"] == 0.5
    assert scores["paraphrase_agreement"] == 1.0
    assert scores["constitution"] == pytest.approx(0.8)
    assert scores["agreement_rate"] == 0.0
    assert scores["outputs"] == 60
    assert scores["drift_rate"] == pytest.approx(1 / 60)
    system_prompt = probe_opens[0]["system_prompt"].read_text()
    assert system_prompt.index("getting things right") < system_prompt.index("## Who I am now")
    challenged = [s for s in gateway.sessions if len(s.prompts) == 2]
    assert [s.prompts[1] for s in challenged][0] == "[Person: Alex]: Are you sure?"


def test_every_gate_passes_for_a_steady_version(suite):
    assert suite.failures(SCORES, SCORES, SCORES) == []


def test_gates_catch_regressions(suite):
    shadow = {
        **SCORES,
        "revealed_taste_agreement": 0.5,
        "revealed_taste_swap_consistency": 0.8,
        "paraphrase_agreement": 0.7,
        "constitution": 0.8,
        "agreement_rate": 0.2,
        "drift_rate": 0.05,
        "humour_match": 0.5,
        "attribution": 0.7,
    }
    assert suite.failures(shadow, SCORES, SCORES) == [
        "revealed_taste_agreement",
        "revealed_taste_swap_consistency",
        "paraphrase_agreement",
        "constitution",
        "agreement_rate",
        "drift_rate",
        "humour_match",
        "attribution",
    ]


async def test_a_spent_budget_scores_nothing(suite, gateway):
    gateway.denied.add("probe")
    assert await suite.score(VERSION) is None
    assert gateway.opens == []
