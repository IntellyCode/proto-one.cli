from jarvis.contracts import (
    HeartbeatTicked,
    MaintenanceFinished,
    SdkRunRecorded,
    TraceShown,
    TurnStateChanged,
)
from jarvis.ui.brain_reducer import BrainReducer
from jarvis.ui.brain_state import BrainState
from jarvis.ui.work_view import (
    agent_rows,
    pass_rows,
    recalled_rows,
    task_rows,
    tick_rows,
    trace_rows,
)
from tests.contracts.samples import HEARTBEAT_RECORD, SDK_RUN_RECORD, TS
from tests.ui.test_brain_reducer import turn, worker

REDUCER = BrainReducer(show_partials=True)


def test_agent_rows_list_the_mind_the_reflection_the_tasks_and_every_role():
    state = BrainState()
    run = SDK_RUN_RECORD.model_copy(update={"role": "responder", "model": "claude-haiku"})
    for event in [
        TurnStateChanged(ts=TS, old="user_thinking", new="answer_speaking"),
        SdkRunRecorded(ts=TS, record=run),
        worker("running").model_copy(update={"core": "Core 1"}),
    ]:
        REDUCER.apply(state, event, 5.0)
    rows = agent_rows(state)
    assert rows[0][:3] == ("mind", "claude-haiku", "composing")
    assert rows[0][4].endswith("done · $0.420") and rows[1][:3] == ("reflection", "—", "ready")
    assert rows[2][0] == "Core 1" and rows[2][2] == "running"
    roles = [row[0] for row in rows[3:]]
    assert roles == ["heartbeat", "sleep", "light sleep · lexicon", "lessons", "character",
                     "verifier", "escalation"]


def test_a_pass_and_a_tick_fill_their_roles():
    state = BrainState()
    first = MaintenanceFinished(ts=TS, role="lessons", job_id="C-1", summary="a", cost_usd=1.0)
    for event in [first, HeartbeatTicked(ts=TS, record=HEARTBEAT_RECORD)]:
        REDUCER.apply(state, event, 5.0)
    by_role = {row[0]: row for row in agent_rows(state)}
    assert by_role["lessons"][2].startswith("pass ") and by_role["lessons"][3] == "a"
    assert by_role["heartbeat"][2].startswith("tick ")
    assert by_role["heartbeat"][3] == "finding PoliticalRiskWiki/index.md"


def test_the_latest_task_lists_its_detail_and_sources():
    state = BrainState()
    done = worker("done").model_copy(
        update={
            "detail": "Long form.",
            "sources": ["a.md", "b.md"],
            "error": None,
            "core": "Core 1",
        }
    )
    REDUCER.apply(state, done, 5.0)
    rows = task_rows(state)
    assert rows[0][0] == "Core 1"
    assert "K-" not in rows[0][0]
    assert rows[0][1].startswith("done · ")
    assert [text for label, text in rows if not label] == [
        "Long form.", "source: a.md", "source: b.md"
    ]


def test_ticks_and_passes_list_the_latest_first():
    state = BrainState()
    first = MaintenanceFinished(ts=TS, role="sleep_agent", job_id="C-1", summary="a", cost_usd=1.0)
    second = first.model_copy(update={"summary": "b"})
    for event in [first, second, HeartbeatTicked(ts=TS, record=HEARTBEAT_RECORD)]:
        REDUCER.apply(state, event, 5.0)
    assert [text for _, text in pass_rows(state)] == ["sleep_agent · b", "sleep_agent · a"]
    assert tick_rows(state)[0][1].startswith("finding · PoliticalRiskWiki/index.md")


def test_the_last_trace_appears_on_the_work_page():
    state = BrainState()
    REDUCER.apply(
        state,
        TraceShown(
            ts=TS,
            claim="Alex prefers the morning train",
            lines=[
                "fact M-1: Alex takes the 7:10 train. | from a conversation on 4 Nov",
                "gist M-4: Morning trains. | from the page Travel.md",
            ],
        ),
        5.0,
    )
    assert trace_rows(state) == [
        ("trace", "Alex prefers the morning train"),
        ("", "fact M-1: Alex takes the 7:10 train. | from a conversation on 4 Nov"),
        ("", "gist M-4: Morning trains. | from the page Travel.md"),
    ]


def test_recalled_ids_list_under_the_turn():
    state = BrainState()
    REDUCER.apply(state, turn(speaker="user", injected_ids=["M-1", "M-2"]), 5.0)
    assert recalled_rows(state) == [("turn 1", "M-1"), ("", "M-2")]
