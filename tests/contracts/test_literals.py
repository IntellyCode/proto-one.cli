from typing import get_args

from jarvis.contracts import (
    InjectionKind,
    IntentionStatus,
    ProposalSource,
    SignalTag,
    TaskDelivery,
    TaskKind,
    ThoughtOutcome,
    ThoughtTarget,
    WorkerNoticeKind,
    WorkerStreamKind,
)


def test_thought_learning_literals_are_exported():
    assert get_args(ThoughtOutcome) == ("welcomed", "taken_up", "waved_off", "rejected", "unclear")
    assert get_args(ThoughtTarget) == (
        "content",
        "relevance",
        "timing",
        "wording",
        "fidelity",
        "unclear",
    )


def test_plan_c_literals_are_exported():
    assert get_args(TaskKind) == ("answer", "research", "code", "write")
    assert get_args(InjectionKind) == (
        "task",
        "second_thought",
        "heartbeat",
        "intention",
        "question",
        "owner_words",
    )
    assert get_args(ProposalSource) == ("worker", "heartbeat", "intention", "question")
    assert get_args(TaskDelivery) == ("now", "on_ask")
    assert get_args(IntentionStatus) == ("open", "done", "dropped")
    assert get_args(WorkerNoticeKind) == ("quiet", "question", "owner_message")
    assert get_args(SignalTag)[-4:] == (
        "Worker question",
        "Last time",
        "Today",
        "Briefing ready",
    )


def test_worker_stream_kinds_are_prompt_text_call_result_question():
    assert get_args(WorkerStreamKind) == ("prompt", "text", "call", "result", "question")
