from datetime import date

from jarvis.config.skills_config import SkillsConfig
from jarvis.contracts import WorkerTaskRecord
from jarvis.skills.draft_check import DraftCheck
from jarvis.skills.new_type import NewType
from jarvis.skills.task_case import TaskCase
from jarvis.skills.type_revision import TypeRevision
from jarvis.skills.worker_type import WorkerType
from tests.config.test_jarvis_config import EXPECTED

NOW = 1_000_000.0


def check(owner_names: set[str] | None = None) -> DraftCheck:
    names = owner_names or set()
    return DraftCheck(SkillsConfig.model_validate(EXPECTED["skills"]), lambda: names)


def case(
    task_id: str,
    day: int,
    worker_type: str | None = None,
    finished_ts: float = NOW,
) -> TaskCase:
    return TaskCase(
        record=WorkerTaskRecord(
            task_id=task_id,
            conversation_id=None,
            origin_turn_id=None,
            question="Draft the email.",
            effort="low",
            created_ts=float(day),
            started_by="quick",
            status="done",
            started_ts=float(day),
            finished_ts=finished_ts,
            speech="Drafted.",
            detail=None,
            sources=[],
            cost_usd=None,
            error=None,
            injected_ids=[],
            worker_type=worker_type,
        ),
        messages=[],
        owner_words=[],
        day=date(2026, 11, day),
    )


def kind(
    slug: str = "email-drafts",
    updated_ts: float = NOW,
    retired: str = "",
    tasks: list[str] | None = None,
) -> WorkerType:
    return WorkerType(
        slug=slug,
        name="Email drafts",
        when="Drafting an email.",
        updated_ts=updated_ts,
        tasks=[] if tasks is None else tasks,
        retired=retired,
        skill="## The work\nWrite it.",
    )


def new(
    tasks: list[str],
    name: str = "email-drafts",
    when: str = "Drafting an email.",
    skill: str = "## The work\nWrite it.",
) -> NewType:
    return NewType(name=name, when=when, skill=skill, tasks=tasks)


def revision(
    tasks: list[str],
    slug: str = "email-drafts",
    when: str | None = None,
    skill: str = "## The work\nWrite it.",
) -> TypeRevision:
    return TypeRevision(type=slug, when=when, skill=skill, tasks=tasks)


def test_a_name_outside_the_slug_shape_is_dropped():
    check_ = check()

    for name in ("a" * 41, "Email drafts", "email_drafts", "-email", ""):
        reason, ids = check_.new(new([], name=name), [], [], lambda slug: False)

        assert (reason, ids) == (
            "its name is a slug of lower-case letters, digits and hyphens up to 40 characters",
            [],
        )


def test_a_slug_in_use_is_dropped():
    reason, ids = check().new(new([]), [], [], lambda slug: slug == "email-drafts")

    assert (reason, ids) == ("the slug email-drafts is taken", [])


def test_a_when_line_outside_its_shape_is_dropped():
    check_ = check()

    for when in ("  ", "w" * 161, "a\nb"):
        reason, _ = check_.new(new([], when=when), [], [], lambda slug: False)

        assert reason == "its when line is one line of 1 to 160 characters"


def test_an_empty_skill_text_is_dropped():
    check_ = check()

    empty, _ = check_.new(new([], skill=" "), [], [], lambda slug: False)

    assert empty == "its skill text is empty"


def test_a_new_type_with_too_few_open_tasks_is_dropped():
    check_ = check()
    two = [case("K-1", 1), case("K-2", 2)]
    one_day = [case("K-1", 1), case("K-2", 1), case("K-3", 1)]

    reason, _ = check_.new(new(["K-1", "K-2"]), two, [], lambda slug: False)
    spanned, _ = check_.new(new(["K-1", "K-2", "K-3"]), one_day, [], lambda slug: False)

    assert reason == "it rests on 2 open tasks, below 3"
    assert spanned == "its tasks span 1 days, below 2"


def test_a_passing_new_draft_returns_its_valid_ids_in_order():
    cases = [case("K-1", 1), case("K-2", 2), case("K-3", 3)]
    draft = new(["K-1", "K-2", "K-1", "K-3", "K-9"])

    reason, ids = check().new(draft, cases, [], lambda slug: False)

    assert (reason, ids) == (None, ["K-1", "K-2", "K-3"])


def test_a_revision_of_no_active_type_is_dropped():
    check_ = check()

    assert check_.revision(revision(["K-1"]), [], []) == "no type is called email-drafts"
    assert check_.revision(revision(["K-1"]), [], [kind(retired="Too rigid.")]) == (
        "email-drafts is retired"
    )


def test_a_revision_needs_a_task_since_the_last_revision_and_a_valid_when():
    check_ = check()
    late = [case("K-1", 1, worker_type="email-drafts", finished_ts=NOW + 10.0)]
    early = [case("K-1", 1, worker_type="email-drafts", finished_ts=NOW - 10.0)]
    long = "Drafting an email or a reply in the owner's voice from his notes. " * 4
    current = kind(updated_ts=NOW).model_copy(update={"when": long})

    assert check_.revision(revision(["K-1"]), late, [kind(updated_ts=NOW)]) is None
    assert check_.revision(revision(["K-1"]), early, [kind(updated_ts=NOW)]) == (
        "none of its tasks ran under the type since its last revision"
    )
    assert check_.revision(revision(["K-1"], when=long), late, [current]) is None
    assert check_.revision(revision(["K-1"], when=f"  {long}\n"), late, [current]) is None
    assert check_.revision(revision(["K-1"], when=long + "More."), late, [current]) == (
        "its when line is one line of 1 to 160 characters"
    )


def test_a_slug_equal_to_an_owner_skill_name_is_dropped():
    draft = NewType(name="calendar-edits", when="Editing.", skill="Do it.", tasks=["a", "b", "c"])

    reason, ids = check({"calendar-edits"}).new(draft, [], [], lambda slug: False)

    assert reason == "the slug calendar-edits is taken"
    assert ids == []
