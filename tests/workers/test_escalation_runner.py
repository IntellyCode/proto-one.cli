from jarvis.workers.escalation_request import EscalationRequest
from jarvis.workers.escalation_runner import EscalationRunner
from tests.fakes import FakeClaudeGateway
from tests.workers.samples import reply

ESCALATION = EscalationRequest(
    origin_role="sleep_agent",
    origin_job_id="J-1",
    question="Does Denis still hold the view on ambiguity premia?",
    evidence="T-4: he said the premium vanishes in the data.",
)


async def test_one_tool_free_query_answers_the_escalation(tmp_path):
    gateway = FakeClaudeGateway()
    gateway.script("escalation", reply("The view changed in turn T-4.", cost=0.4))
    prompt = tmp_path / "escalation.md"
    cwd = tmp_path / "run" / "escalation"
    result = await EscalationRunner(gateway, prompt, cwd, 2.5).run(ESCALATION)
    assert result.escalation_id == ESCALATION.escalation_id
    assert result.answer == "The view changed in turn T-4."
    assert result.cost_usd == 0.4
    assert cwd.is_dir()
    assert gateway.opens == [
        {
            "role": "escalation",
            "effort": "high",
            "job_id": ESCALATION.escalation_id,
            "system_prompt": prompt,
            "cwd": cwd,
            "max_turns": 1,
            "max_budget_usd": 2.5,
            "stateless": True,
        }
    ]
    [session] = gateway.sessions
    [query] = session.prompts
    assert "sleep_agent" in query
    assert ESCALATION.question in query
    assert ESCALATION.evidence in query
    assert session.closed
