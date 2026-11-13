import math
from collections import Counter

from jarvis.contracts.events.event import Event
from jarvis.contracts.events.human_state import HumanState
from jarvis.contracts.events.presence_rollup import PresenceRollup
from jarvis.contracts.events.presence_transition import PresenceTransition
from jarvis.contracts.literals import Activity
from jarvis.contracts.records.expression import Expression
from jarvis.contracts.records.face_frame import FaceFrame
from jarvis.vision.description_template import DescriptionTemplate

ROLLUP_S = 60.0


class StateAggregator:
    """Folds per-frame perception into human states, presence transitions and rollups.

    One `HumanState` is emitted per second. A `PresenceTransition` is emitted once a change of
    `(present, identity, attention, activity)` has held for `debounce_s`. A `PresenceRollup` is
    emitted for each wall-clock minute, once the first update of the next minute arrives; its
    affect means cover the updates whose expression has a confidence above 0.
    """

    def __init__(self, debounce_s: float) -> None:
        self._debounce_s = debounce_s
        self._template = DescriptionTemplate()
        self._next_state_ts: float | None = None
        self._absent_since_ts: float | None = None
        self._was_present = False
        self._candidate: tuple | None = None
        self._candidate_ts = 0.0
        self._emitted: tuple | None = None
        self._window_start: float | None = None
        self._reset_window()

    def update(
        self,
        face: FaceFrame,
        activity: tuple[Activity, float],
        expression: Expression,
        n_people: int,
        ts: float,
    ) -> list[Event]:
        """Adds one face-rate update and returns the events it completes.

        Args:
            face: The latest face frame.
            activity: The latest activity label and confidence.
            expression: The latest affect estimate.
            n_people: The number of people in view.
            ts: Wall-clock time of the update.
        """
        label, activity_conf = activity
        present = n_people > 0
        if self._was_present and not present:
            self._absent_since_ts = ts
        self._was_present = present
        events: list[Event] = []

        if self._window_start is None:
            self._window_start = math.floor(ts / ROLLUP_S) * ROLLUP_S
        elif ts >= self._window_start + ROLLUP_S:
            events.append(self._rollup(ts))
            self._window_start = math.floor(ts / ROLLUP_S) * ROLLUP_S
            self._reset_window()
        self._n_updates += 1
        self._n_present += present
        self._activities[label] += 1
        self._n_faces += face.face_present
        if expression.conf > 0 and expression.valence is not None:
            self._valences.append(expression.valence)
            self._arousals.append(expression.arousal)

        key = (present, None, face.gaze, label)
        if key != self._candidate:
            self._candidate, self._candidate_ts = key, ts
        if self._candidate != self._emitted and ts - self._candidate_ts >= self._debounce_s:
            self._emitted = self._candidate
            events.append(
                PresenceTransition(
                    ts=ts,
                    present=present,
                    identity=None,
                    attention=face.gaze,
                    activity=label,
                    conf=activity_conf,
                )
            )

        due = self._next_state_ts
        if due is None or ts >= due:
            self._next_state_ts = ts + 1.0 if due is None or due + 1.0 <= ts else due + 1.0
            state = HumanState(
                ts=ts,
                present=present,
                n_people=n_people,
                identity=None,
                identity_conf=0.0,
                attention=face.gaze,
                head_yaw_deg=face.head_yaw_deg,
                head_pitch_deg=face.head_pitch_deg,
                expression=expression,
                activity=label,
                activity_conf=activity_conf,
                description="",
                description_source="template",
                description_age_s=0.0,
            )
            description = self._template.render(state, self._absent_since_ts)
            events.append(state.model_copy(update={"description": description}))
        return events

    def _rollup(self, ts: float) -> PresenceRollup:
        return PresenceRollup(
            ts=ts,
            window_start=self._window_start,
            present_fraction=self._n_present / self._n_updates,
            dominant_activity=self._activities.most_common(1)[0][0],
            mean_valence=sum(self._valences) / len(self._valences) if self._valences else None,
            mean_arousal=sum(self._arousals) / len(self._arousals) if self._arousals else None,
            n_frames_with_face=self._n_faces,
        )

    def _reset_window(self) -> None:
        self._n_updates = 0
        self._n_present = 0
        self._n_faces = 0
        self._activities: Counter[Activity] = Counter()
        self._valences: list[float] = []
        self._arousals: list[float] = []
