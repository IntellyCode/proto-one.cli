from jarvis.contracts import SystemStatus, TurnView
from jarvis.ui.status_line import LOOK, WORD_LOOK, StatusLine, phase, slots
from tests.brain.fakes import HUMAN_STATE
from tests.workers.samples import running


def view(state: str) -> TurnView:
    return TurnView(state=state)


def system(name: str, status: str) -> tuple[str, SystemStatus]:
    return name, SystemStatus(system=name, status=status, detail=None, took_s=None)


UP = dict([system("mind", "ready"), system("voice", "ready")])


def test_renders_state_presence_and_tasks_by_core_name():
    task = running("K-7", "low").model_copy(update={"core": "Core 1"})
    line = StatusLine().render(view("answer_speaking"), HUMAN_STATE, [task], True, UP)
    assert "K-" not in line
    assert line == "▶ speaking · ◆ working | present, screen, typing | tasks: Core 1 low running"


def test_a_user_pause_reads_holding():
    line = StatusLine().render(view("user_thinking"), None, [], False, UP)
    assert line.startswith("● listening | ")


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


def test_a_pause_with_a_provisional_turn_reads_thinking():
    assert phase("user_paused", False, UP, provisional=True) == "THINKING"
    assert phase("user_paused", False, UP) == "HOLDING"
    assert phase("user_thinking", False, UP, provisional=True) == "HOLDING"


def test_the_slots_name_the_audio_the_mind_and_the_hands():
    def words(turn_state="idle", playing=False, **fields):
        flags = dict(
            muted=False, hearing=False, closing=False, typing=False, generating=False,
            working=False, transcribing=False,
        )
        return slots(turn_state, playing, **{**flags, **fields})

    assert words() == ("idle", "", "")
    assert words("user_speaking", transcribing=True, muted=True) == ("transcribing", "", "")
    assert words(transcribing=True, working=True) == ("transcribing", "", "working")
    assert words("user_speaking") == ("listening", "", "")
    assert words("user_thinking") == ("listening", "", "")
    assert words(hearing=True, generating=True) == ("listening", "thinking", "")
    assert words(muted=True) == ("quiet", "", "")
    assert words(generating=True) == ("quiet", "thinking", "")
    assert words(working=True) == ("quiet", "", "working")
    assert words(playing=True, generating=True, working=True) == ("speaking", "", "working")
    assert words(playing=True, typing=True) == ("typing", "", "")
    assert words(closing=True) == ("closing", "", "")
    assert set(WORD_LOOK) == {
        "closing", "speaking", "typing", "listening", "transcribing", "quiet", "thinking",
        "working", "idle",
    }


def test_the_status_line_joins_the_slots():
    line = StatusLine().render(view("answer_speaking"), None, [], False, UP)
    assert line.startswith("○ quiet · ⠋ thinking | ")
    task = running("K-7", "low")
    assert StatusLine().render(view("idle"), None, [task], False, UP).startswith(
        "○ quiet · ◆ working | "
    )
    assert StatusLine().render(view("idle"), None, [], False, UP).startswith("○ idle | ")
