import pytest

from jarvis.turns.face_cues import ABSENT, FaceCues
from tests.turns.fakes import frame

NOW = 1_000.0


def test_no_frames_yield_an_absent_summary():
    assert FaceCues().summarize([], NOW) == ABSENT


def test_frames_older_than_500_ms_are_ignored():
    assert FaceCues().summarize([frame(NOW - 0.6, "agent")], NOW) == ABSENT


def test_frames_without_a_face_are_ignored():
    assert FaceCues().summarize([frame(NOW, None)], NOW) == ABSENT


def test_gaze_returning_to_the_agent_after_looking_away():
    frames = [frame(NOW - 0.2, "away"), frame(NOW - 0.1, "away"), frame(NOW, "agent")]
    summary = FaceCues().summarize(frames, NOW)
    assert summary.face_present
    assert summary.gaze == "agent"
    assert summary.gaze_returned_to_agent


def test_gaze_held_on_the_agent_is_no_return():
    frames = [frame(NOW - 0.1, "agent"), frame(NOW, "agent")]
    assert not FaceCues().summarize(frames, NOW).gaze_returned_to_agent


def test_jaw_mean_and_brow_slope_per_second():
    frames = [
        frame(NOW - 0.2, "away", jaw=0.1, brow=0.1),
        frame(NOW - 0.1, "away", jaw=0.2, brow=0.2),
        frame(NOW, "away", jaw=0.3, brow=0.3),
    ]
    summary = FaceCues().summarize(frames, NOW)
    assert summary.jaw_open == pytest.approx(0.2)
    assert summary.brow_lowerer_slope == pytest.approx(1.0)


def test_one_frame_has_no_brow_slope():
    assert FaceCues().summarize([frame(NOW, "screen")], NOW).brow_lowerer_slope is None
