from jarvis.contracts import SystemStatus, TurnView
from jarvis.ui.status_line import LOOK, StatusLine, phase, tally
from tests.brain.fakes import HUMAN_STATE
from tests.workers.samples import running


def view(state: str, p_end: float | None = None) -> TurnView:
    return TurnView(state=state, p_end=p_end, hold_reason=None, held_since_ts=None)


def system(name: str, status: str) -> tuple[str, SystemStatus]:
    return name, SystemStatus(system=name, status=status, detail=None, took_s=None)


UP = dict([system("mind", "ready"), system("voice", "ready")])


def test_renders_state_presence_and_tasks_by_core_name():
    task = running("K-7", "low").model_copy(update={"core": "Core 1"})
    line = StatusLine().render(view("answer_speaking"), HUMAN_STATE, [task], True, UP)
    assert "K-" not in line
    assert line == "▶ SPEAKING | present, screen, typing | tasks: Core 1 low running"


def test_renders_absence_and_no_tasks():
    absent = HUMAN_STATE.model_copy(update={"present": False})
    line = StatusLine().render(view("idle"), absent, [], False, UP)
    assert line == "● LISTENING | absent | tasks: none"


def test_leaves_presence_out_without_a_human_state():
    assert StatusLine().render(view("idle"), None, [], False, {}) == "● LISTENING | tasks: none"


def test_shows_p_end_with_the_state_and_a_user_pause_reads_holding():
    line = StatusLine().render(view("user_thinking", 0.314), None, [], False, UP)
    assert line.startswith("◐ HOLDING (p=0.31) | ")


def test_loading_and_closing_carry_their_tally():
    loading = dict([system("mind", "loading"), system("voice", "waiting"), system("vad", "ready")])
    assert StatusLine().render(view("idle"), None, [], False, loading).startswith("⠋ LOADING 1/3")
    closing = dict([system("mind", "closed"), system("vad", "closing")])
    assert StatusLine().render(view("idle"), None, [], False, closing).startswith("⠋ CLOSING 1/2")
    assert tally(loading) == "1/3"


def test_the_word_follows_playback_and_the_reply():
    assert phase("answer_speaking", False, UP) == "THINKING"
    assert phase("interjecting", False, UP) == "THINKING"
    assert phase("answer_speaking", True, UP) == "SPEAKING"
    assert phase("idle", True, UP) == "SPEAKING"
    assert phase("user_speaking", False, UP) == "HEARING"
    assert phase("idle", False, UP, hearing=True) == "HEARING"
    assert phase("user_paused", False, UP) == "HOLDING"
    assert phase("idle", False, UP, muted=True) == "MUTED"
    assert phase("idle", False, UP, closing=True) == "CLOSING"
    assert phase("idle", False, {}) == "LISTENING"
    assert phase("idle", True, UP, typing=True) == "TYPING"
    assert set(LOOK) == {
        "LOADING", "LISTENING", "HEARING", "HOLDING", "THINKING", "SPEAKING", "TYPING", "MUTED",
        "CLOSING",
    }


def test_a_usage_paused_mind_counts_as_reported():
    paused = dict([system("mind", "usage_paused"), system("voice", "ready")])
    assert phase("idle", False, paused) == "LISTENING"
