from datetime import date

from jarvis.contracts import WorkerTaskRecord
from jarvis.skills.task_case import TaskCase


def case(skills: list[str], worker_type: str | None = None) -> TaskCase:
    return TaskCase(
        record=WorkerTaskRecord(
            task_id="K-1",
            conversation_id=None,
            origin_turn_id=None,
            question="Draft the email.",
            effort="low",
            created_ts=1.0,
            started_by="quick",
            status="done",
            started_ts=1.0,
            finished_ts=2.0,
            speech="Drafted.",
            detail=None,
            sources=[],
            cost_usd=None,
            error=None,
            injected_ids=[],
            worker_type=worker_type,
            skills=skills,
        ),
        messages=[],
        owner_words=[],
        day=date(2026, 11, 1),
    )


def test_a_task_runs_under_a_slug_held_in_skills():
    assert case(["email-drafts", "calendar-edits"]).runs_under("email-drafts")


def test_a_record_from_before_skills_runs_under_its_worker_type():
    assert case([], worker_type="email-drafts").runs_under("email-drafts")
