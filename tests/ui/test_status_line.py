from jarvis.contracts import TurnView
from jarvis.ui.status_line import StatusLine
from tests.brain.fakes import HUMAN_STATE
from tests.workers.samples import running


def view(state: str, p_end: float | None = None) -> TurnView:
    return TurnView(state=state, p_end=p_end, hold_reason=None, held_since_ts=None)


def test_renders_state_presence_tasks_and_spend():
    line = StatusLine().render(
        view("answer_speaking"), HUMAN_STATE, [running("K-7", "low")], 0.4217
    )
    assert line == (
        "answer speaking | present, screen, typing | tasks: K-7 low running | $0.42 today"
    )


def test_renders_absence_and_no_tasks():
    absent = HUMAN_STATE.model_copy(update={"present": False})
    line = StatusLine().render(view("idle"), absent, [], 0.0)
    assert line == "idle | absent | tasks: none | $0.00 today"


def test_leaves_presence_out_without_a_human_state():
    assert StatusLine().render(view("idle"), None, [], 0.0) == "idle | tasks: none | $0.00 today"


def test_shows_p_end_with_the_state():
    line = StatusLine().render(view("user_thinking", 0.314), None, [], 0.0)
    assert line.startswith("user thinking (p=0.31) | ")
