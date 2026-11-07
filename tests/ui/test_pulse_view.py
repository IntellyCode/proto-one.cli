from jarvis.contracts import HeartbeatTicked
from jarvis.ui.brain_reducer import BrainReducer
from jarvis.ui.brain_state import BrainState
from jarvis.ui.pulse_view import tick_rows
from tests.contracts.samples import HEARTBEAT_RECORD, TS


def test_rows_list_the_ticks_latest_first():
    state = BrainState()
    quiet = HEARTBEAT_RECORD.model_copy(update={"outcome": "quiet", "page": None, "summary": None})
    for record in (HEARTBEAT_RECORD, quiet):
        BrainReducer(show_partials=True).apply(state, HeartbeatTicked(ts=TS, record=record), 1.0)
    rows = tick_rows(state)
    assert [row[1:] for row in rows] == [
        ("—", "quiet", ""),
        ("PoliticalRiskWiki/index.md", "finding", "A new link between two pages."),
    ]
