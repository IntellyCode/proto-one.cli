from jarvis.workers.escalation_request import EscalationRequest


def escalation(question: str, evidence: str = "T-2.") -> EscalationRequest:
    return EscalationRequest(
        origin_role="sleep_agent", origin_job_id="C-1", question=question, evidence=evidence
    )


def test_escalation_id_follows_origin_and_question():
    first = escalation("Which reading holds?")
    assert first.escalation_id.startswith("K-")
    assert len(first.escalation_id) == 28
    assert escalation("Which reading holds?", "T-9.").escalation_id == first.escalation_id
    assert escalation("Which view holds?").escalation_id != first.escalation_id
