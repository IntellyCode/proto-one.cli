from jarvis.contracts import MaintenanceFinished, TurnRecorded
from jarvis.ui.brain_reducer import BrainReducer
from jarvis.ui.brain_state import BrainState
from jarvis.ui.memory_view import pass_rows, recalled_rows
from tests.contracts.samples import TS, TURN_RECORD


def test_rows_show_the_last_recall_and_the_passes_latest_first():
    state = BrainState()
    reducer = BrainReducer(show_partials=True)
    reducer.apply(state, TurnRecorded(ts=TS, record=TURN_RECORD), 1.0)
    for summary, cost in (("2 gists", 0.04), ("1 lesson", None)):
        event = MaintenanceFinished(ts=TS, role="sleep_agent", job_id="J", summary=summary,
                                    cost_usd=cost)
        reducer.apply(state, event, 2.0)
    assert recalled_rows(state) == [("M-1",), ("M-2",)]
    rows = pass_rows(state)
    assert [(row[2], row[3]) for row in rows] == [("1 lesson", "—"), ("2 gists", "0.040")]
