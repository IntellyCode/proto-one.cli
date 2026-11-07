from pathlib import Path

import pytest

from jarvis.config import JarvisConfig
from jarvis.turns.face_cues import ABSENT
from jarvis.turns.face_summary import FaceSummary
from jarvis.turns.fusion_inputs import FusionInputs
from jarvis.turns.fusion_rule import FusionRule

CONFIG = JarvisConfig.load(Path(__file__).parents[2] / "config" / "jarvis.yaml").turns


def face(gaze, returned=False, jaw=0.3, slope=0.0) -> FaceSummary:
    return FaceSummary(
        face_present=True,
        gaze=gaze,
        gaze_returned_to_agent=returned,
        jaw_open=jaw,
        brow_lowerer_slope=slope,
    )


PLANNING = face("away", jaw=0.05, slope=0.5)


@pytest.mark.parametrize(
    ("state", "silence_ms", "p_audio", "summary", "action", "mode"),
    [
        ("user_paused", 250, 0.9, face("screen"), "commit", "confident"),
        ("user_paused", 250, 0.9, ABSENT, "commit", "confident"),
        ("user_paused", 500, 0.9, face("agent"), "commit", "confident"),
        ("user_paused", 200, 0.9, face("screen"), "wait", None),
        ("user_paused", 300, 0.9, face("away"), "wait", None),
        ("user_paused", 800, 0.9, face("away"), "commit", "late_commit"),
        ("user_paused", 800, 0.9, PLANNING, "commit", "late_commit"),
        ("user_paused", 200, 0.5, face("agent"), "hold", None),
        ("user_paused", 200, None, ABSENT, "hold", None),
        ("user_paused", 300, 0.9, PLANNING, "hold", None),
        ("user_thinking", 1000, 0.9, face("agent", returned=True), "commit", "gaze_commit"),
        ("user_thinking", 1000, 0.2, face("agent", returned=True), "wait", None),
        ("user_thinking", 1000, 0.9, face("agent"), "wait", None),
        ("user_thinking", 2400, 0.2, face("away"), "wait", None),
        ("user_thinking", 2500, 0.2, face("away"), "commit", "hold_expired"),
        ("user_thinking", 2500, None, ABSENT, "commit", "hold_expired"),
    ],
)
def test_rule_table(state, silence_ms, p_audio, summary, action, mode):
    inputs = FusionInputs(
        silence_ms=silence_ms, p_audio=p_audio, face=summary, state=state, n_words=5
    )
    verdict = FusionRule(CONFIG).decide(inputs)
    assert (verdict.action, verdict.mode) == (action, mode)
