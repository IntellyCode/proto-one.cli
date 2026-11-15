import pytest
from loguru import logger

from jarvis.lessons.opus_escalation import OpusEscalation
from jarvis.lessons.rule_escalation import RuleEscalation
from jarvis.workers.escalation_result import EscalationResult

ITEM = RuleEscalation(item="G-1", question="Is it one rule?", reason="unclear")


@pytest.fixture
def lines():
    messages = []
    sink = logger.add(messages.append, level="INFO", format="{message}")
    yield messages
    logger.remove(sink)


async def test_an_answer_returns_with_its_cost(lines):
    requests = []

    async def escalate(request):
        requests.append(request)
        return EscalationResult(
            escalation_id=request.escalation_id, answer="the answer", cost_usd=0.02
        )

    escalation = OpusEscalation(escalate, "lessons", "nightly", "night")
    assert await escalation.ask(ITEM, "[G-1]", "Reply with JSON.", "J-1") == (
        "the answer",
        0.02,
        False,
    )
    [request] = requests
    assert (request.origin_role, request.origin_job_id, request.effort) == (
        "lessons",
        "J-1",
        "high",
    )
    assert (request.question, request.evidence) == ("Is it one rule?", "[G-1]\n\nReply with JSON.")
    assert f"lessons nightly escalates {request.escalation_id} to Opus\n" in lines


async def test_a_refusal_stops_the_remaining_escalations(lines):
    async def escalate(request):
        raise RuntimeError("cap spent")

    escalation = OpusEscalation(escalate, "lessons", "weekly", "week")
    assert await escalation.ask(ITEM, "[G-1]", "", "J-1") == (None, None, True)
    assert any(line.endswith("refused: cap spent\n") for line in lines)


async def test_a_failed_call_leaves_the_item_for_the_next_period(lines):
    async def escalate(request):
        raise ConnectionError("network down")

    escalation = OpusEscalation(escalate, "lessons", "weekly", "week")
    assert await escalation.ask(ITEM, "[G-1]", "", "J-1") == (None, None, False)
    assert any("failed; G-1 waits for the next week: network down" in line for line in lines)


async def test_without_an_escalation_path_the_item_waits(lines):
    escalation = OpusEscalation(None, "lessons", "nightly", "night")
    assert await escalation.ask(ITEM, "[G-1]", "", "J-1") == (None, None, False)
    assert "lessons item G-1 waits: no escalation path\n" in lines


async def test_the_request_is_recorded_under_the_pass_role():
    requests = []

    async def escalate(request):
        requests.append(request)
        return EscalationResult(
            escalation_id=request.escalation_id, answer="the answer", cost_usd=0.0
        )

    escalation = OpusEscalation(escalate, "lessons", "nightly", "night")
    await escalation.ask(ITEM, "[G-1]", "", "J-1")
    [request] = requests
    assert request.origin_role == "lessons"
