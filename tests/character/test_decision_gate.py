from types import SimpleNamespace

from jarvis.character.candidate_decision import CandidateDecision
from jarvis.character.decision_gate import DecisionGate
from tests.character.samples import trait


class StubConsistency:
    """Stand-in for `ConsistencyCheck` that records the prediction and returns a fixed agreement."""

    def __init__(self, agreement: int):
        self.agreement_value = agreement
        self.predicted: list = []

    async def agreement(self, pairs, predicted, job_id):
        """Records `predicted` and returns the fixed agreement."""
        self.predicted.append(predicted)
        return self.agreement_value


PAIR = (SimpleNamespace(id="M-1"), SimpleNamespace(id="M-2"))


def decision(op: str, text: str | None = "I open with the answer.", **fields) -> CandidateDecision:
    return CandidateDecision(
        trait_id="TR-1",
        recognise="like",
        op=op,
        text=text,
        reason="A-1 shows it.",
        **fields,
    )


def gate(config, agreement: int = 4) -> DecisionGate:
    return DecisionGate(config.character, StubConsistency(agreement))


def test_a_decline_is_allowed(config):
    source = trait("TR-1", "habit", "words", 0.0)
    assert gate(config).refusal(source, decision("decline"), {}) is None


def test_an_adopt_of_an_active_trait_is_refused(config):
    active = trait("TR-1", "habit", "words", 0.0)
    assert gate(config).refusal(active, decision("adopt"), {}) == (
        "Op adopt does not apply to a active trait"
    )


def test_a_merge_without_a_live_target_is_refused(config):
    source = trait("TR-1", "habit", "words", 0.0)
    assert gate(config).refusal(source, decision("merge", target_id="TR-GONE"), {}) == (
        "Merge target TR-GONE is no live trait"
    )


def test_a_reword_without_text_is_refused(config):
    source = trait("TR-1", "habit", "words", 0.0)
    assert gate(config).refusal(source, decision("reword", text=None), {}) == (
        "Op reword without a trait text"
    )


async def test_gated_refuses_a_revision_over_the_weekly_limit(config):
    source = trait("TR-1", "habit", "words", 0.0)
    reason = await gate(config).gated(source, decision("reword"), [], "J-1", 2, 0, 1)
    assert reason == "Rate limit: this week's revisions went to more pressure"


async def test_gated_refuses_a_new_trait_over_the_weekly_limit(config):
    candidate = trait("TR-1", "habit", "words", 0.0, stage="candidate")
    reason = await gate(config).gated(candidate, decision("adopt"), [], "J-1", 0, 1, 1)
    assert reason == "Rate limit: this week's new trait went to more pressure"


async def test_gated_refuses_a_new_trait_over_the_active_limit(config):
    candidate = trait("TR-1", "habit", "words", 0.0, stage="candidate")
    reason = await gate(config).gated(candidate, decision("adopt"), [], "J-1", 0, 0, 24)
    assert reason == "Rate limit: 24 live traits"


async def test_gated_refuses_a_taste_trait_the_held_out_pairs_deny(config):
    candidate = trait("TR-1", "taste_ideas", "words", 0.0, stage="candidate")
    reason = await gate(config, agreement=2).gated(
        candidate, decision("adopt", predictions={"P1": "A"}), [PAIR] * 4, "J-1", 0, 0, 1
    )
    assert reason == "Consistency: 2 of 4 held-out pairs predicted"


async def test_gated_with_no_held_out_pairs_refuses_the_taste_trait(config):
    candidate = trait("TR-1", "taste_ideas", "words", 0.0, stage="candidate")
    reason = await gate(config).gated(candidate, decision("adopt"), [], "J-1", 0, 0, 1)
    assert reason == "Consistency: 0 of 0 held-out pairs predicted"
