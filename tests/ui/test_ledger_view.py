from jarvis.contracts import SdkRunRecorded
from jarvis.ui.brain_reducer import BrainReducer
from jarvis.ui.brain_state import BrainState
from jarvis.ui.ledger_view import RECENT, recent_rows, role_rows
from tests.contracts.samples import SDK_RUN_RECORD, TS


def test_rows_total_by_role_and_list_the_recent_runs():
    state = BrainState()
    bridge = SDK_RUN_RECORD.model_copy(update={"role": "bridge", "model": "haiku",
                                               "cost_usd": 0.002})
    for record in [SDK_RUN_RECORD, SDK_RUN_RECORD, *[bridge] * RECENT]:
        BrainReducer(show_partials=True).apply(state, SdkRunRecorded(ts=TS, record=record), 1.0)
    assert role_rows(state) == [
        ("worker", "claude-opus", "2", "0.840"),
        ("bridge", "haiku", str(RECENT), "0.020"),
    ]
    recent = recent_rows(state)
    assert len(recent) == RECENT and {row[1] for row in recent} == {"bridge"}
