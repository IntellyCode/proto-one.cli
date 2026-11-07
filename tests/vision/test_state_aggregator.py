import pytest

from jarvis.contracts.events.human_state import HumanState
from jarvis.contracts.events.presence_rollup import PresenceRollup
from jarvis.contracts.events.presence_transition import PresenceTransition
from jarvis.contracts.records.expression import Expression
from jarvis.contracts.records.face_frame import FaceFrame
from jarvis.vision.state_aggregator import StateAggregator

T0 = 1_762_400_040.0
HZ = 15
NO_AFFECT = Expression(top_label=None, valence=None, arousal=None, conf=0.0)
HAPPY = Expression(top_label="happiness", valence=0.6, arousal=0.4, conf=0.7)


def face(ts: float, present: bool = True) -> FaceFrame:
    value = 0.1 if present else None
    return FaceFrame(
        ts=ts,
        face_present=present,
        gaze="screen" if present else None,
        gaze_conf=0.9 if present else 0.0,
        head_yaw_deg=value,
        head_pitch_deg=value,
        jaw_open=value,
        brow_lowerer=value,
        eyes_closed=value,
        lip_corner_pull=value,
        upper_lip_raiser=value,
        mouth_funnel_or_pucker=value,
    )


def run(aggregator, start: int, stop: int, activity="typing", expression=NO_AFFECT, present=True):
    events = []
    for i in range(start, stop):
        ts = T0 + i / HZ
        events += aggregator.update(
            face(ts, present), (activity, 0.8), expression, int(present), ts
        )
    return events


def of(events, kind):
    return [e for e in events if isinstance(e, kind)]


def test_one_human_state_per_second():
    states = of(run(StateAggregator(2.0), 0, 46), HumanState)
    assert [s.ts - T0 for s in states] == pytest.approx([0.0, 1.0, 2.0, 3.0])
    state = states[-1]
    assert state.identity is None
    assert state.present and state.attention == "screen" and state.activity == "typing"
    assert state.description == "A person is typing at the desk, looking at the screen."


def test_transition_only_after_change_persists_for_debounce():
    aggregator = StateAggregator(2.0)
    first = of(run(aggregator, 0, 45), PresenceTransition)
    assert [t.ts - T0 for t in first] == pytest.approx([2.0])
    assert of(run(aggregator, 45, 70, activity="reading"), PresenceTransition) == []
    assert of(run(aggregator, 70, 105), PresenceTransition) == []
    later = of(run(aggregator, 105, 150, activity="reading"), PresenceTransition)
    assert [t.ts - T0 for t in later] == pytest.approx([9.0])
    assert later[0].activity == "reading" and later[0].identity is None


def test_rollup_per_minute_without_affect_has_no_mean_valence():
    aggregator = StateAggregator(2.0)
    events = run(aggregator, 0, 30 * HZ) + run(aggregator, 30 * HZ, 61 * HZ, present=False)
    rollups = of(events, PresenceRollup)
    assert len(rollups) == 1
    rollup = rollups[0]
    assert rollup.window_start == T0
    assert rollup.present_fraction == pytest.approx(0.5)
    assert rollup.n_frames_with_face == 30 * HZ
    assert rollup.mean_valence is None and rollup.mean_arousal is None


def test_rollup_averages_affect_over_frames_with_affect():
    aggregator = StateAggregator(2.0)
    events = run(aggregator, 0, 20 * HZ, expression=HAPPY) + run(aggregator, 20 * HZ, 61 * HZ)
    rollup = of(events, PresenceRollup)[0]
    assert rollup.mean_valence == pytest.approx(0.6)
    assert rollup.mean_arousal == pytest.approx(0.4)
    assert rollup.dominant_activity == "typing"


def test_empty_room_description_counts_from_departure():
    aggregator = StateAggregator(2.0)
    run(aggregator, 0, 15)
    states = of(run(aggregator, 15, 15 + 70 * HZ, present=False), HumanState)
    assert states[-1].description == "Nobody is in view; a person left 1 minute ago."
