import json

from jarvis.character.candidate_decider import CandidateDecider
from jarvis.character.candidate_decision import CandidateDecision
from jarvis.character.candidate_prompts import CandidatePrompts
from jarvis.workers.escalation_result import EscalationResult
from tests.character.samples import reply, trait
from tests.fakes.owner import owner


class Escalations:
    """Stand-in for the escalation callable that records every request and answers from a script.

    Args:
        answer: The decision the answer carries as JSON.
        error: The error the call raises in place of an answer.
    """

    def __init__(self, answer: dict | None = None, error: Exception | None = None):
        self.answer = answer
        self.error = error
        self.requests = []

    async def __call__(self, request):
        """Records `request` and returns its scripted answer, or raises its scripted error."""
        self.requests.append(request)
        if self.error is not None:
            raise self.error
        return EscalationResult(
            escalation_id=request.escalation_id, answer=json.dumps(self.answer), cost_usd=0.1
        )


def decision(trait_id: str, op: str, text: str | None = "I reworded it.", **fields) -> dict:
    return {
        "trait_id": trait_id,
        "recognise": "like",
        "op": op,
        "text": text,
        "reason": "A-1 shows it.",
        **fields,
    }


def build(gateway, prompts, config, store, core, escalate) -> CandidateDecider:
    render = CandidatePrompts(store, core, config.character, owner())
    return CandidateDecider(
        gateway,
        prompts,
        escalate,
        render,
        config.character,
        config.paths.data_dir / "run" / "personality",
    )


async def test_decide_asks_one_query_per_block_with_the_header_first(
    gateway, prompts, config, store, core
):
    decider = build(gateway, prompts, config, store, core, Escalations())
    gateway.script(
        "personality",
        reply(decision("TR-1", "reword")),
        reply(decision("TR-2", "reword")),
    )
    traits = {
        "TR-1": trait("TR-1", "habit", "I open with the answer.", 0.0),
        "TR-2": trait("TR-2", "habit", "I name the risk first.", 0.0),
    }
    decisions = await decider.decide(["block one", "block two"], traits, "J-1")
    header = await CandidatePrompts(store, core, config.character, owner()).header(traits)
    assert (decisions[0].trait_id, decisions[1].trait_id) == ("TR-1", "TR-2")
    assert gateway.sessions[0].prompts == [f"{header}\nblock one", "block two"]
    assert gateway.sessions[0].closed
    assert gateway.opens[0]["effort"] == "medium"


async def test_escalations_replace_the_first_flagged_decision(
    gateway, prompts, config, store, core
):
    escalations = Escalations(decision("TR-1", "strengthen", text=None))
    decider = build(gateway, prompts, config, store, core, escalations)
    due = [trait("TR-1", "character", "I keep promises.", 0.0)]
    decisions = {0: CandidateDecision.model_validate(decision("TR-1", "reword"))}
    escalated, waiting = await decider.escalations(
        due, decisions, ["block"], {"TR-1": []}, "J-1"
    )
    assert waiting == set()
    answer, escalation_id = escalated[0]
    assert answer.op == "strengthen"
    assert escalation_id == escalations.requests[0].escalation_id
    assert "TR-1" in escalations.requests[0].question


async def test_an_escalation_refusal_marks_the_candidate_waiting(
    gateway, prompts, config, store, core
):
    decider = build(
        gateway, prompts, config, store, core, Escalations(error=RuntimeError("no pool"))
    )
    due = [trait("TR-1", "character", "I keep promises.", 0.0)]
    decisions = {0: CandidateDecision.model_validate(decision("TR-1", "reword"))}
    escalated, waiting = await decider.escalations(
        due, decisions, ["block"], {"TR-1": []}, "J-1"
    )
    assert escalated == {}
    assert waiting == {0}
