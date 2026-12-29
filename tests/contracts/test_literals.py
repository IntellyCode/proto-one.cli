from typing import get_args

from jarvis.contracts import InjectionKind, IntentionStatus, Role


def test_injection_kinds_are_the_lean_four():
    assert get_args(InjectionKind) == ("intention", "status", "session", "agent")
    assert get_args(IntentionStatus) == ("open", "done", "dropped")


def test_roles_are_those_of_system_1_its_helpers_and_interpretation():
    assert get_args(Role) == (
        "responder",
        "summary",
        "memory",
        "probe",
        "agent",
        "exchange",
        "interpretation",
    )
