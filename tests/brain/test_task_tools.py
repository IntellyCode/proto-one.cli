import pytest

from jarvis.brain.owner_turn import OwnerTurn
from jarvis.brain.task_admission import TaskAdmission
from jarvis.brain.task_origin import TaskOrigin
from jarvis.brain.task_schema import START_TASK_SCHEMA
from jarvis.brain.task_tools import TaskTools
from jarvis.contracts import Heard, HeardRun, WorkerTaskRecord
from tests.brain.fakes import FakeTasks
from tests.memory.samples import turn
from tests.reflection.fakes import FakeTurns

NOW = 1_000.0
QUICK_STARTED = (
    "Started ({task_id}) on {model}; its result comes back to you. You already said so; the "
    "reply ends here unless more was asked."
)


class GuestSpeakers:
    """`SpeakerRuns` stand-in whose utterance carries the owner and a guest."""

    short_run_s = 1.5

    def of(self, utterance_id: str | None) -> Heard:
        """Returns one known owner run and one known guest run."""
        return Heard(
            runs=[
                HeardRun(
                    person_id="owner",
                    display="Denis",
                    band="known",
                    text="Edit the budget.",
                    start_ts=0.0,
                    end_ts=1.0,
                ),
                HeardRun(
                    person_id="guest-1",
                    display="Guest 1",
                    band="known",
                    text="Make it bigger.",
                    start_ts=1.0,
                    end_ts=2.0,
                ),
            ]
        )


def record(
    task_id: str = "K-1",
    status: str = "running",
    writes: list[str] | None = None,
    owner_started: bool = True,
) -> WorkerTaskRecord:
    """Returns a task record that writes the given folders."""
    return WorkerTaskRecord(
        task_id=task_id,
        conversation_id="C-1",
        origin_turn_id="T-1",
        question="Edit the budget.",
        effort="low",
        created_ts=NOW - 30.0,
        started_by="quick",
        status=status,
        started_ts=None if status == "queued" else NOW - 20.0,
        finished_ts=None if status in ("queued", "running") else NOW - 1.0,
        speech="The budget is updated." if status == "done" else None,
        detail="Two figures changed." if status == "done" else None,
        sources=["notes/budget.md"] if status == "done" else [],
        cost_usd=None,
        error=None,
        injected_ids=[],
        writes=[] if writes is None else writes,
        owner_started=owner_started,
    )


class FakeTypes:
    """`WorkerTypes` stand-in with one fixed admission and a record of every slug."""

    def __init__(self, admitted: tuple[str | None, str | None] = (None, None)):
        self.admitted = admitted
        self.slugs: list[str] = []

    def menu(self) -> str:
        """Returns the menu."""
        return "## My worker types\nNone yet; the skill pass makes them."

    def section(self, slug: str) -> str | None:
        """Returns no section."""
        return None

    def admit(self, slug: str) -> tuple[str | None, str | None]:
        """Records the slug and returns the fixed admission."""
        self.slugs.append(slug)
        return self.admitted


def make_tools(
    started_by: str,
    tasks: FakeTasks,
    turns: FakeTurns,
    root,
    speakers=None,
    auto: bool = True,
    types=None,
    screen: bool = True,
    skills=None,
    requester: str | None = "T-1",
) -> TaskTools:
    async def origin() -> TaskOrigin:
        return TaskOrigin(
            conversation_id="C-1", origin_turn_id="T-1", requester_turn_id=requester
        )

    return TaskTools(
        tasks,
        TaskAdmission(root=root, trusted=[], auto=auto),
        OwnerTurn(turns, speakers),
        origin,
        started_by,
        owner_label="Denis",
        clock=lambda: NOW,
        types=types,
        screen=screen,
        skills=skills,
    )


@pytest.fixture
def tasks() -> FakeTasks:
    return FakeTasks()


@pytest.fixture
def owner_turns() -> FakeTurns:
    return FakeTurns(turn("T-1", "C-1", 900.0, "Do it.", speaker="user", channel="text"))


@pytest.fixture
def guest_turns() -> FakeTurns:
    return FakeTurns(turn("T-1", "C-1", 900.0, "Edit the budget.", speaker="user"))


async def call(tools: TaskTools, name: str, args: dict) -> str:
    handler = next(definition.handler for definition in tools.tools() if definition.name == name)
    result = await handler(args)
    return result["content"][0]["text"]


BRIEF = {
    "said": "Write up the urn notes, please.",
    "question": "Write the urn notes into notes/urns.md.",
    "done_when": "the three figures with the page each comes from",
    "effort": "medium",
    "model": "sonnet",
}

SCREEN_REFUSAL = (
    "Task K-1 works at Denis's screen and takes its follow-ups from the quick self, who relays "
    "Denis's words; pass your idea to the quick self as a thought."
)

OWNER_REFUSAL = "Task K-1 acts on Denis's own words; ask him."


@pytest.mark.parametrize("started_by", ["quick", "reflection"])
async def test_start_task_carries_the_brief_fields_and_the_model(
    tasks, owner_turns, tmp_path, started_by
):
    folder = tmp_path / "notes"
    folder.mkdir()
    tools = make_tools(started_by, tasks, owner_turns, tmp_path)
    reply = await call(
        tools, "start_task", {**BRIEF, "cwd": str(folder), "writes": [str(folder)]}
    )
    [made] = tasks.records
    assert (made.said, made.question, made.done_when) == (
        BRIEF["said"],
        BRIEF["question"],
        BRIEF["done_when"],
    )
    assert (made.effort, made.model) == ("medium", "sonnet")
    assert (made.cwd, made.writes) == (str(folder), [str(folder)])
    assert (made.conversation_id, made.origin_turn_id) == ("C-1", "T-1")
    assert made.started_by == started_by
    if started_by == "quick":
        assert reply == QUICK_STARTED.format(task_id=made.task_id, model=made.model)
    else:
        assert reply == (
            f"Task {made.task_id} is queued; its full result starts your next pass."
        )


async def test_a_task_started_from_the_owners_turn_is_owner_started(
    tasks, owner_turns, tmp_path
):
    tools = make_tools("quick", tasks, owner_turns, tmp_path)
    await call(tools, "start_task", BRIEF)
    [made] = tasks.records
    assert made.owner_started is True


async def test_a_reflection_task_is_never_owner_started(tasks, owner_turns, tmp_path):
    tools = make_tools("reflection", tasks, owner_turns, tmp_path)
    await call(tools, "start_task", BRIEF)
    [made] = tasks.records
    assert made.owner_started is False


async def test_a_screen_task_from_the_owners_turn_carries_the_flag(
    tasks, owner_turns, tmp_path
):
    tools = make_tools("quick", tasks, owner_turns, tmp_path)
    await call(tools, "start_task", {**BRIEF, "screen": True})
    [made] = tasks.records
    assert made.screen is True
    assert made.owner_started is True


async def test_a_task_without_the_screen_argument_leaves_the_flag_off(
    tasks, owner_turns, tmp_path
):
    tools = make_tools("quick", tasks, owner_turns, tmp_path)
    await call(tools, "start_task", BRIEF)
    [made] = tasks.records
    assert made.screen is False


async def test_a_reflection_task_drops_the_screen_flag(tasks, owner_turns, tmp_path):
    tools = make_tools("reflection", tasks, owner_turns, tmp_path)
    await call(tools, "start_task", {**BRIEF, "screen": True})
    [made] = tasks.records
    assert made.screen is False


async def test_a_screen_task_from_a_guest_turn_drops_the_flag(tasks, guest_turns, tmp_path):
    tools = make_tools("quick", tasks, guest_turns, tmp_path)
    await call(tools, "start_task", {**BRIEF, "screen": True})
    [made] = tasks.records
    assert made.screen is False
    assert made.persistent is False


async def test_a_screen_task_stays_with_the_owner(tasks, owner_turns, tmp_path):
    tools = make_tools("quick", tasks, owner_turns, tmp_path)
    await call(tools, "start_task", {**BRIEF, "screen": True})
    [made] = tasks.records
    assert made.persistent is True


async def test_a_second_screen_start_goes_to_the_living_screen_task(
    tasks, owner_turns, tmp_path
):
    tools = make_tools("quick", tasks, owner_turns, tmp_path)
    await call(tools, "start_task", {**BRIEF, "screen": True})
    await call(tools, "start_task", {**BRIEF, "screen": True})
    [made] = tasks.records
    assert [task_id for task_id, _ in tasks.messages] == [made.task_id]
    assert f'"{BRIEF["said"]}"' in tasks.messages[0][1]


async def test_a_persistent_request_stays_with_the_owner(tasks, owner_turns, tmp_path):
    tools = make_tools("quick", tasks, owner_turns, tmp_path)
    await call(tools, "start_task", {**BRIEF, "persistent": True})
    [made] = tasks.records
    assert made.persistent is True


async def test_a_reflection_task_starts_no_companion(tasks, owner_turns, tmp_path):
    tools = make_tools("reflection", tasks, owner_turns, tmp_path)
    await call(tools, "start_task", {**BRIEF, "persistent": True})
    [made] = tasks.records
    assert made.persistent is False


def test_start_task_offers_persistent_to_system_one_alone(tasks, owner_turns, tmp_path):
    quick = make_tools("quick", tasks, owner_turns, tmp_path)
    assert "persistent" in schema_of(quick)["properties"]
    reflection = make_tools("reflection", tasks, owner_turns, tmp_path)
    assert "persistent" not in schema_of(reflection)["properties"]
    assert START_TASK_SCHEMA["properties"]["persistent"]["type"] == "boolean"


def test_start_task_offers_the_screen_argument():
    assert START_TASK_SCHEMA["properties"]["screen"]["type"] == "boolean"
    assert "screen" not in START_TASK_SCHEMA["required"]


def schema_of(tools: TaskTools) -> dict:
    return next(
        definition.input_schema
        for definition in tools.tools()
        if definition.name == "start_task"
    )


def test_start_task_offers_screen_with_the_switch_on(tasks, owner_turns, tmp_path):
    tools = make_tools("quick", tasks, owner_turns, tmp_path, screen=True)
    assert "screen" in schema_of(tools)["properties"]


def test_start_task_leaves_screen_out_with_the_switch_off(tasks, owner_turns, tmp_path):
    tools = make_tools("quick", tasks, owner_turns, tmp_path, screen=False)
    assert "screen" not in schema_of(tools)["properties"]
    assert "screen" in START_TASK_SCHEMA["properties"]


async def test_a_screen_flag_with_the_switch_off_drops_the_flag(tasks, owner_turns, tmp_path):
    tools = make_tools("quick", tasks, owner_turns, tmp_path, screen=False)
    await call(tools, "start_task", {**BRIEF, "screen": True})
    [made] = tasks.records
    assert made.screen is False


def test_start_task_offers_worker_type_only_with_types(tasks, owner_turns, tmp_path):
    typed = make_tools("quick", tasks, owner_turns, tmp_path, types=FakeTypes())
    schema = next(
        definition.input_schema
        for definition in typed.tools()
        if definition.name == "start_task"
    )
    assert schema["properties"]["worker_type"]["type"] == "string"
    plain = make_tools("quick", tasks, owner_turns, tmp_path)
    schema = next(
        definition.input_schema
        for definition in plain.tools()
        if definition.name == "start_task"
    )
    assert "worker_type" not in schema["properties"]


async def test_a_named_type_reaches_the_request(tasks, owner_turns, tmp_path):
    types = FakeTypes(("email-drafts", None))
    tools = make_tools("quick", tasks, owner_turns, tmp_path, types=types)
    reply = await call(tools, "start_task", {**BRIEF, "worker_type": "email-drafts"})
    [made] = tasks.records
    assert made.worker_type == "email-drafts"
    assert types.slugs == ["email-drafts"]
    assert reply == QUICK_STARTED.format(task_id=made.task_id, model=made.model)


async def test_a_refused_type_leaves_the_task_without_one(tasks, owner_turns, tmp_path):
    line = "No worker type is called x; the task runs without one."
    tools = make_tools("quick", tasks, owner_turns, tmp_path, types=FakeTypes((None, line)))
    reply = await call(tools, "start_task", {**BRIEF, "worker_type": "x"})
    [made] = tasks.records
    assert made.worker_type is None
    assert reply.endswith(line)


def test_start_task_requires_the_model_and_names_no_kind():
    assert "model" in START_TASK_SCHEMA["required"]
    assert "kind" not in START_TASK_SCHEMA["properties"]


def test_the_model_guide_names_the_three_models():
    description = START_TASK_SCHEMA["properties"]["model"]["description"]
    assert "haiku for quick and simple work" in description
    assert "sonnet for moderate work" in description
    assert "opus for hard work where speed matters less" in description


@pytest.mark.parametrize("started_by", ["quick", "reflection"])
async def test_a_guest_writing_task_starts_read_only(
    tasks, guest_turns, tmp_path, started_by
):
    tools = make_tools(started_by, tasks, guest_turns, tmp_path, GuestSpeakers())
    reply = await call(tools, "start_task", {**BRIEF, "writes": [str(tmp_path)]})
    [made] = tasks.records
    assert made.writes == []
    assert "this one runs read-only" in reply


@pytest.mark.parametrize("started_by", ["quick", "reflection"])
async def test_a_folder_outside_returns_the_refusal_and_submits_nothing(
    tasks, owner_turns, tmp_path, started_by
):
    tools = make_tools(started_by, tasks, owner_turns, tmp_path)
    reply = await call(tools, "start_task", {**BRIEF, "cwd": "/etc"})
    assert reply == (
        "These folders lie outside your folder and the trusted folders: /etc. "
        "Name folders inside them and start the task again."
    )
    assert tasks.records == []


@pytest.mark.parametrize("started_by", ["quick", "reflection"])
async def test_a_message_to_a_writing_task_from_a_guest_turn_is_refused(
    tasks, guest_turns, owner_turns, tmp_path, started_by
):
    tasks.records.append(record(writes=[str(tmp_path)]))
    guest = make_tools(started_by, tasks, guest_turns, tmp_path, GuestSpeakers())
    reply = await call(guest, "message_task", {"task_id": "K-1", "text": "Use 2019."})
    assert reply == OWNER_REFUSAL
    assert tasks.messages == []

    owner = make_tools(started_by, tasks, owner_turns, tmp_path)
    await call(owner, "message_task", {"task_id": "K-1", "text": "Use 2019."})
    assert tasks.messages == [("K-1", "Use 2019.")]


@pytest.mark.parametrize("started_by", ["quick", "reflection"])
async def test_a_relaunch_of_a_writing_task_needs_the_owner(
    tasks, guest_turns, owner_turns, tmp_path, started_by
):
    tasks.records.append(record(writes=[str(tmp_path)]))
    guest = make_tools(started_by, tasks, guest_turns, tmp_path, GuestSpeakers())
    reply = await call(
        guest, "relaunch_task", {"task_id": "K-1", "effort": "high", "model": "opus"}
    )
    assert reply == OWNER_REFUSAL
    assert tasks.relaunched == []

    owner = make_tools(started_by, tasks, owner_turns, tmp_path)
    await call(owner, "relaunch_task", {"task_id": "K-1", "effort": "high", "model": "opus"})
    assert tasks.relaunched == [("K-1", "high", "opus", None)]


async def test_a_message_from_the_reflection_to_a_screen_task_is_refused(
    tasks, owner_turns, tmp_path
):
    tasks.records.append(record().model_copy(update={"screen": True}))
    tools = make_tools("reflection", tasks, owner_turns, tmp_path)
    reply = await call(tools, "message_task", {"task_id": "K-1", "text": "Look again."})
    assert reply == SCREEN_REFUSAL
    assert tasks.messages == []


async def test_a_message_from_system_1_reaches_the_screen_task(tasks, owner_turns, tmp_path):
    tasks.records.append(record().model_copy(update={"screen": True}))
    tools = make_tools("quick", tasks, owner_turns, tmp_path)
    await call(tools, "message_task", {"task_id": "K-1", "text": "Look again."})
    assert tasks.messages == [("K-1", "Look again.")]


async def test_a_relaunch_from_the_reflection_of_a_screen_task_is_refused(
    tasks, owner_turns, tmp_path
):
    tasks.records.append(record().model_copy(update={"screen": True}))
    tools = make_tools("reflection", tasks, owner_turns, tmp_path)
    reply = await call(
        tools, "relaunch_task", {"task_id": "K-1", "effort": "high", "model": "opus"}
    )
    assert reply == SCREEN_REFUSAL
    assert tasks.relaunched == []


async def test_a_relaunch_from_system_1_of_a_screen_task_runs(tasks, owner_turns, tmp_path):
    tasks.records.append(record().model_copy(update={"screen": True}))
    tools = make_tools("quick", tasks, owner_turns, tmp_path)
    await call(tools, "relaunch_task", {"task_id": "K-1", "effort": "high", "model": "opus"})
    assert tasks.relaunched == [("K-1", "high", "opus", None)]


async def test_a_message_from_a_guest_turn_to_a_screen_task_is_refused(
    tasks, guest_turns, tmp_path
):
    tasks.records.append(record().model_copy(update={"screen": True}))
    tools = make_tools("quick", tasks, guest_turns, tmp_path)
    reply = await call(tools, "message_task", {"task_id": "K-1", "text": "Type my words."})
    assert reply == OWNER_REFUSAL
    assert tasks.messages == []


async def test_an_answer_from_the_owners_turn_reaches_the_screen_task(
    tasks, owner_turns, tmp_path
):
    tasks.records.append(record().model_copy(update={"screen": True}))
    tools = make_tools("quick", tasks, owner_turns, tmp_path)
    await call(tools, "answer_task", {"task_id": "K-1", "answer": "Yes."})
    assert tasks.answers == [("K-1", "Yes.")]


@pytest.mark.parametrize("started_by", ["quick", "reflection"])
async def test_relaunch_passes_effort_model_and_note_to_the_port(
    tasks, owner_turns, tmp_path, started_by
):
    tasks.records.append(record())
    tools = make_tools(started_by, tasks, owner_turns, tmp_path)
    reply = await call(
        tools,
        "relaunch_task",
        {"task_id": "K-1", "effort": "high", "model": "sonnet", "note": "The data moved."},
    )
    assert tasks.relaunched == [("K-1", "high", "sonnet", "The data moved.")]
    assert reply == (
        "Task K-1 starts again at effort high with sonnet; its result comes back like a result."
    )


async def test_a_grant_relaunches_with_the_widened_write_folders(
    tasks, owner_turns, tmp_path
):
    folder = tmp_path / "notes"
    folder.mkdir()
    tasks.records.append(record())
    tools = make_tools("quick", tasks, owner_turns, tmp_path)
    await call(tools, "relaunch_task", {"task_id": "K-1", "writes": [str(folder)]})
    assert tasks.relaunched == [("K-1", None, None, None, [str(folder)])]


async def test_a_grant_follows_the_owners_request_after_he_spoke_again(
    tasks, owner_turns, tmp_path
):
    folder = tmp_path / "notes"
    folder.mkdir()
    tasks.records.append(record().model_copy(update={"origin_turn_id": "T-0"}))
    tools = make_tools("quick", tasks, owner_turns, tmp_path)
    await call(tools, "relaunch_task", {"task_id": "K-1", "writes": [str(folder)]})
    assert tasks.relaunched == [("K-1", None, None, None, [str(folder)])]


async def test_a_task_from_the_reflection_stays_read_only(tasks, owner_turns, tmp_path):
    tasks.records.append(
        record(owner_started=False).model_copy(update={"started_by": "reflection"})
    )
    tools = make_tools("quick", tasks, owner_turns, tmp_path)
    await call(tools, "relaunch_task", {"task_id": "K-1", "writes": [str(tmp_path)]})
    assert tasks.relaunched == []


async def test_a_task_started_from_a_guest_turn_stays_read_only(
    tasks, owner_turns, tmp_path
):
    tasks.records.append(record(owner_started=False))
    tools = make_tools("quick", tasks, owner_turns, tmp_path)
    await call(tools, "relaunch_task", {"task_id": "K-1", "writes": [str(tmp_path)]})
    assert tasks.relaunched == []


async def test_a_grant_outside_the_folder_returns_the_refusal(
    tasks, owner_turns, tmp_path
):
    tasks.records.append(record())
    tools = make_tools("quick", tasks, owner_turns, tmp_path)
    reply = await call(tools, "relaunch_task", {"task_id": "K-1", "writes": ["/etc"]})
    assert reply.startswith("These folders lie outside your folder")
    assert tasks.relaunched == []


async def test_a_grant_in_safe_mode_returns_the_read_only_line(
    tasks, owner_turns, tmp_path
):
    tasks.records.append(record())
    tools = make_tools("quick", tasks, owner_turns, tmp_path, auto=False)
    await call(tools, "relaunch_task", {"task_id": "K-1", "writes": [str(tmp_path)]})
    assert tasks.relaunched == []


@pytest.mark.parametrize("started_by", ["quick", "reflection"])
async def test_task_result_reads_a_task_from_an_earlier_run_and_releases_it(
    tasks, owner_turns, tmp_path, started_by
):
    held = record("K-2", "done")
    held.held = True
    tasks.earlier.append(held)
    tools = make_tools(started_by, tasks, owner_turns, tmp_path)
    reply = await call(tools, "task_result", {"task_id": "K-2"})
    assert reply == (
        "Task K-2 done: Edit the budget.\nThe budget is updated.\nTwo figures changed.\n"
        "Sources: notes/budget.md"
    )
    assert tasks.all() == []
    assert tasks.released == (["K-2"] if started_by == "quick" else [])


def test_answer_task_is_served_to_system_1_only(tasks, owner_turns, tmp_path):
    quick = make_tools("quick", tasks, owner_turns, tmp_path)
    reflection = make_tools("reflection", tasks, owner_turns, tmp_path)
    assert [definition.name for definition in quick.tools()][-1] == "answer_task"
    assert "answer_task" not in [definition.name for definition in reflection.tools()]


async def test_answer_task_answers_through_the_port(tasks, owner_turns, tmp_path):
    tasks.records.append(record("K-3"))
    tools = make_tools("quick", tasks, owner_turns, tmp_path)
    reply = await call(tools, "answer_task", {"task_id": "K-3", "answer": "The 2019 edition."})
    assert reply == "Answered; K-3 continues."
    assert tasks.answers == [("K-3", "The 2019 edition.")]
    tasks.question_open = False
    closed = await call(tools, "answer_task", {"task_id": "K-3", "answer": "Again."})
    assert closed == "K-3 is asking nothing at the moment."


@pytest.mark.parametrize("started_by", ["quick", "reflection"])
async def test_the_failed_start_line_reads_stopped_before_it_started(
    tasks, owner_turns, tmp_path, started_by
):
    tasks.refuse = True
    tools = make_tools(started_by, tasks, owner_turns, tmp_path)
    reply = await call(
        tools,
        "start_task",
        {
            "said": "q",
            "question": "q",
            "done_when": "the answer",
            "effort": "high",
            "model": "sonnet",
        },
    )
    [made] = tasks.records
    assert reply == (
        f"Task {made.task_id} stopped before it started: daily worker budget reached."
    )


@pytest.mark.parametrize("started_by", ["quick", "reflection"])
async def test_message_task_returns_the_ports_line(tasks, owner_turns, tmp_path, started_by):
    tasks.records.append(record())
    tools = make_tools(started_by, tasks, owner_turns, tmp_path)
    reply = await call(tools, "message_task", {"task_id": "K-1", "text": "Use 2019."})
    assert reply == "Sent to K-1; its reply comes back like a result."
    assert tasks.messages == [("K-1", "Use 2019.")]


async def test_message_task_from_system_1_names_its_sender(tasks, owner_turns, tmp_path):
    tasks.records.append(record())
    tools = make_tools("quick", tasks, owner_turns, tmp_path)
    await call(tools, "message_task", {"task_id": "K-1", "text": "Use 2019."})
    assert tasks.senders == ["quick"]


async def test_message_task_from_system_2_names_no_sender(tasks, owner_turns, tmp_path):
    tasks.records.append(record())
    tools = make_tools("reflection", tasks, owner_turns, tmp_path)
    await call(tools, "message_task", {"task_id": "K-1", "text": "Use 2019."})
    assert tasks.senders == [None]


async def test_relaunch_and_answer_name_system_1_as_sender(tasks, owner_turns, tmp_path):
    tasks.records.append(record())
    tools = make_tools("quick", tasks, owner_turns, tmp_path)
    await call(tools, "relaunch_task", {"task_id": "K-1", "note": "The data moved."})
    await call(tools, "answer_task", {"task_id": "K-1", "answer": "The 2019 edition."})
    assert tasks.senders == ["quick", "quick"]


def test_cancel_task_description_names_the_held_result_it_drops(
    tasks, owner_turns, tmp_path
):
    tools = make_tools("quick", tasks, owner_turns, tmp_path)
    description = next(
        definition.description
        for definition in tools.tools()
        if definition.name == "cancel_task"
    )
    assert "drops a held result" in description


@pytest.mark.parametrize("started_by", ["quick", "reflection"])
async def test_cancel_task_reports_whether_the_task_was_active(
    tasks, owner_turns, tmp_path, started_by
):
    tasks.records.append(record("K-1", "running"))
    tools = make_tools(started_by, tasks, owner_turns, tmp_path)
    assert await call(tools, "cancel_task", {"task_id": "K-1"}) == "Task K-1 is cancelled."
    assert await call(tools, "cancel_task", {"task_id": "K-9"}) == "Task K-9 has ended."
    assert tasks.cancelled == ["K-1", "K-9"]


async def test_an_answer_to_a_writing_task_from_a_guest_turn_is_refused(
    tasks, guest_turns, owner_turns, tmp_path
):
    tasks.records.append(record(writes=[str(tmp_path)]))
    guest = make_tools("quick", tasks, guest_turns, tmp_path, GuestSpeakers())
    reply = await call(guest, "answer_task", {"task_id": "K-1", "answer": "The 2019 edition."})
    assert reply == OWNER_REFUSAL
    assert tasks.answers == []

    owner = make_tools("quick", tasks, owner_turns, tmp_path)
    reply = await call(owner, "answer_task", {"task_id": "K-1", "answer": "The 2019 edition."})
    assert reply == "Answered; K-1 continues."
    assert tasks.answers == [("K-1", "The 2019 edition.")]


async def test_an_answer_to_a_reading_task_needs_no_owner(tasks, guest_turns, tmp_path):
    tasks.records.append(record())
    tools = make_tools("quick", tasks, guest_turns, tmp_path, GuestSpeakers())
    reply = await call(tools, "answer_task", {"task_id": "K-1", "answer": "The 2019 edition."})
    assert reply == "Answered; K-1 continues."
    assert tasks.answers == [("K-1", "The 2019 edition.")]
    unknown = await call(tools, "answer_task", {"task_id": "K-9", "answer": "Anything."})
    assert unknown == "Task K-9 is unknown."


class FakeSkills:
    """`OwnerSkills` stand-in that admits the names it was built with."""

    def __init__(self, known: tuple[str, ...] = ("probe-skill",)):
        self.known = known
        self.asked: list[list[str]] = []

    def admit(self, names: list[str]) -> tuple[list[str], str | None]:
        """Records the names and returns the known ones with the line for the rest."""
        self.asked.append(names)
        unknown = [name for name in names if name not in self.known]
        line = f"No skill is called {', '.join(unknown)}; the task runs without them."
        return [name for name in names if name in self.known], line if unknown else None


def start_schema(typed: bool, skilled: bool, tasks, owner_turns, tmp_path) -> dict:
    tools = make_tools(
        "quick",
        tasks,
        owner_turns,
        tmp_path,
        types=FakeTypes() if typed else None,
        skills=FakeSkills() if skilled else None,
    )
    return schema_of(tools)


@pytest.mark.parametrize(
    ("typed", "skilled"), [(False, False), (True, False), (False, True), (True, True)]
)
def test_start_task_offers_worker_type_and_skills_by_what_exists(
    typed, skilled, tasks, owner_turns, tmp_path
):
    properties = start_schema(typed, skilled, tasks, owner_turns, tmp_path)["properties"]
    assert ("worker_type" in properties) is typed
    assert ("skills" in properties) is skilled
    if skilled:
        assert properties["skills"]["type"] == "array"


def test_start_task_without_types_or_skills_is_the_base_schema(tasks, owner_turns, tmp_path):
    assert start_schema(False, False, tasks, owner_turns, tmp_path) == START_TASK_SCHEMA


async def test_admitted_skills_reach_the_request_and_unknown_ones_get_a_line(
    tasks, owner_turns, tmp_path
):
    skills = FakeSkills()
    tools = make_tools("quick", tasks, owner_turns, tmp_path, skills=skills)
    reply = await call(tools, "start_task", {**BRIEF, "skills": ["probe-skill", "ghost"]})
    [made] = tasks.records
    assert made.skills == ["probe-skill"]
    assert skills.asked == [["probe-skill", "ghost"]]
    assert reply.endswith("No skill is called ghost; the task runs without them.")


async def test_a_task_without_skills_carries_none(tasks, owner_turns, tmp_path):
    tools = make_tools("quick", tasks, owner_turns, tmp_path, skills=FakeSkills())
    await call(tools, "start_task", BRIEF)
    [made] = tasks.records
    assert made.skills == []


async def test_a_message_to_a_task_without_the_owners_tools_names_the_way_to_get_them(
    tasks, owner_turns, tmp_path
):
    tasks.records.append(record(owner_started=False))
    tools = make_tools("quick", tasks, owner_turns, tmp_path)
    reply = await call(tools, "message_task", {"task_id": "K-1", "text": "Retry."})
    assert tasks.messages == [("K-1", "Retry.")]
    assert reply.endswith(
        "Task K-1 runs without Denis's tools; a new task started from Denis's current turn "
        "carries them."
    )


async def test_a_message_to_an_owner_started_task_adds_no_line(tasks, owner_turns, tmp_path):
    tasks.records.append(record())
    tools = make_tools("quick", tasks, owner_turns, tmp_path)
    reply = await call(tools, "message_task", {"task_id": "K-1", "text": "Retry."})
    assert reply == "Sent to K-1; its reply comes back like a result."


async def test_a_task_started_after_a_reload_asked_by_the_owner_gets_the_owner_tools(
    tasks, owner_turns, tmp_path
):
    tools = make_tools("quick", tasks, owner_turns, tmp_path, requester="T-1")
    await call(tools, "start_task", BRIEF)
    assert tasks.records[0].owner_started is True


async def test_a_task_started_after_a_reload_with_no_requesting_turn_gets_none(
    tasks, owner_turns, tmp_path
):
    tools = make_tools("quick", tasks, owner_turns, tmp_path, requester=None)
    await call(tools, "start_task", BRIEF)
    assert tasks.records[0].owner_started is False
