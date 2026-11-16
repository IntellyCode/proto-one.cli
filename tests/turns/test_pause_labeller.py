import pytest

from jarvis.contracts import PauseRecord, TurnRecord
from jarvis.turns.pause_labeller import PauseLabeller
from tests.turns.fakes import pause, turn

WINDOW_MS = 1500.0


def user_turn(turn_id: str, start: float, end: float, person: str | None, text: str) -> TurnRecord:
    return turn("C-1", text).model_copy(
        update={"turn_id": turn_id, "t_start": start, "t_end": end, "person_id": person}
    )


def false_commit(resume_ms: float = 1000.0) -> PauseRecord:
    """Returns a false commit of turn `T-1`, committed at 1000.2 and resumed `resume_ms` in."""
    return pause("committed_then_resumed", 0.9, resume_ms).model_copy(update={"turn_id": "T-1"})


SPOKEN = user_turn("T-1", 998.0, 1000.0, "owner", "what is the plan")


@pytest.mark.parametrize(
    ("resumed", "resume_ms", "label"),
    [
        (user_turn("T-2", 1001.0, 1003.0, "owner", "and the budget too"), 1000.0, "false_commit"),
        (user_turn("T-2", 1001.0, 1003.0, "PN-7", "and the budget too"), 1000.0, "end"),
        (user_turn("T-2", 1001.0, 1001.4, "owner", "Yeah, sure."), 1000.0, "end"),
        (user_turn("T-2", 1002.0, 1004.0, "owner", "and the budget too"), 1900.0, "end"),
    ],
)
def test_a_false_commit_stands_for_the_same_speaker_with_more_than_a_backchannel_in_the_window(
    resumed: TurnRecord, resume_ms: float, label: str
):
    (sample,) = PauseLabeller([SPOKEN, resumed], WINDOW_MS).samples([false_commit(resume_ms)])
    assert (sample.label, sample.person_id) == (label, "owner")
    assert (sample.resume_ms is None) == (label == "end")


def test_a_hold_belongs_to_the_turn_that_spans_it_and_a_turn_without_a_person_to_the_owner():
    guest = user_turn("T-3", 999.0, 1003.0, "PN-7", "so the answer is")
    unnamed = user_turn("T-4", 1004.0, 1006.0, None, "so the answer is")
    hold = pause("user_resumed", 0.1, 500.0)
    later = hold.model_copy(update={"started_ts": 1003.5, "ended_ts": 1004.0})
    samples = PauseLabeller([guest, unnamed], WINDOW_MS).samples([hold, later])
    assert [s.person_id for s in samples] == ["PN-7", "owner"]
    assert [s.label for s in samples] == ["hold", "hold"]
