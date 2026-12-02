from typing import get_args

from jarvis.contracts import InjectionKind, IntentionStatus, ProposalSource, Role


def test_injection_kinds_and_proposal_sources_are_the_lean_four():
    assert get_args(InjectionKind) == ("intention", "status", "session", "agent")
    assert get_args(ProposalSource) == ("intention", "status", "session", "agent")
    assert get_args(IntentionStatus) == ("open", "done", "dropped")


def test_roles_are_the_responder_summary_memory_probe_agent_and_exchange():
    assert get_args(Role) == (
        "responder",
        "summary",
        "memory",
        "probe",
        "agent",
        "exchange",
    )
