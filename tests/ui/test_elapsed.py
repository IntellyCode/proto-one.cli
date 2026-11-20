from jarvis.ui.brain_reducer import BrainReducer
from jarvis.ui.brain_state import BrainState
from jarvis.ui.elapsed import run_time
from tests.ui.test_worker_picker import worker


def test_the_clock_counts_the_last_run_and_a_resumed_task_starts_at_zero():
    state, reducer = BrainState(), BrainReducer(True)
    first = dict(started_ts=100.0)
    reducer.apply(state, worker("K-1", 100.0, **first), 100.0)
    reducer.apply(state, worker("K-1", 160.0, status="done", finished_ts=160.0, **first), 160.0)
    assert run_time(state.workers["K-1"], 9999.0) == "1m00s"
    reducer.apply(state, worker("K-1", 5000.0, status="queued", **first), 5000.0)
    reducer.apply(state, worker("K-1", 5001.0, **first), 5001.0)
    assert run_time(state.workers["K-1"], 5001.0) == "0s"
    assert run_time(state.workers["K-1"], 5066.0) == "1m05s"
