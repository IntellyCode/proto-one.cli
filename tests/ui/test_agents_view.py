from jarvis.contracts import MaintenanceFinished, SdkRunRecorded, TurnStateChanged
from jarvis.ui.agents_view import agent_rows, latest_task
from jarvis.ui.brain_reducer import BrainReducer
from jarvis.ui.brain_state import BrainState
from tests.contracts.samples import SDK_RUN_RECORD, TS
from tests.ui.test_brain_reducer import worker

REDUCER = BrainReducer(show_partials=True)


def test_rows_follow_the_session_events():
    state = BrainState()
    done = worker("done").model_copy(
        update={"cost_usd": 0.42, "detail": "Long form.", "sources": ["a.md", "b.md"]}
    )
    responder = SDK_RUN_RECORD.model_copy(update={"role": "responder", "model": "haiku",
                                                  "cost_usd": 0.01})
    for event in [
        TurnStateChanged(ts=TS, old="idle", new="user_thinking"),
        SdkRunRecorded(ts=TS, record=responder),
        SdkRunRecorded(ts=TS, record=SDK_RUN_RECORD),
        done,
        MaintenanceFinished(ts=TS, role="lessons", job_id="J", summary="1 lesson", cost_usd=None),
    ]:
        REDUCER.apply(state, event, 1.0)
    rows = agent_rows(state)
    assert rows[0] == ("responder", "haiku", "composing", "turn 0", "0.010")
    assert rows[1][:3] == ("bridge", "—", "ready")
    assert rows[2] == ("worker K-1", "claude-opus high", "done", "K-1 done", "0.420")
    assert rows[3][0] == "lessons" and rows[3][3] == "1 lesson"
    assert latest_task(state)[2:] == ["K-1 done", "Long form.", "source: a.md", "source: b.md"]


def test_an_empty_session_lists_the_live_agents_only():
    assert [row[0] for row in agent_rows(BrainState())] == ["responder", "bridge"]
    assert latest_task(BrainState()) == []
