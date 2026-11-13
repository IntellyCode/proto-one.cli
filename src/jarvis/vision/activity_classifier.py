from collections import deque

import numpy as np

from jarvis.contracts.literals import Activity
from jarvis.vision.pose_observation import PoseObservation

WINDOW_S = 3.0
ABSENT_S = 2.0
WALK_S = 1.0
WALK_SHRINK = 0.3
EDGE = 0.1
VISIBLE = 0.5
JITTER_SW = 0.02
GESTURE_SW_PER_S = 1.0
NEAR_SW = 0.5
FOREARM_DEG = 35.0
LEAN_WIDTH_RATIO = 0.9
LEAN_RISE_SW = 0.1
STAND_THIGH_TORSO = 0.5
TYPING_PITCH_DEG = (10.0, 30.0)
READING_PITCH_DEG = 10.0
PHONE_PITCH_DEG = 35.0

NOSE = 0
EARS = [7, 8]
SHOULDERS = [11, 12]
ELBOWS = [13, 14]
WRISTS = [15, 16]
HIPS = [23, 24]
KNEES = [25, 26]
DESK: set[Activity] = {"sitting", "typing", "reading"}


class ActivityClassifier:
    """Labels the person's activity with geometric rules over a 3 s window of pose keypoints.

    Distances are measured in shoulder widths (sw). The rules apply in order and the first match
    wins:

    - `absent`: nobody seen for 2 s; a shorter gap keeps the previous label.
    - `walking_away`: the keypoint box shrinks by over 30 % within 1 s, or its centre lies in the
      outer 10 % of the frame width.
    - `standing`: hips and knees visible, thighs longer vertically than half the torso.
    - `on_phone`: a wrist within 0.5 sw of an ear, or head pitch over 35 deg down with both wrists
      within 0.5 sw of each other below the nose.
    - `gesturing`: mean wrist speed over 1 sw per second.
    - `leaning_back`: shoulder width under 0.9 of the desk baseline, the nose 0.1 sw above the
      baseline, and the hands off the desk. The baseline is the window mean of the last
      `sitting`, `typing` or `reading` label.
    - `typing`: hands on the desk (both wrists below the shoulder line, forearms within 35 deg of
      horizontal), wrist jitter over 0.02 sw, head pitch 10 to 30 deg down.
    - `reading`: head pitch over 10 deg down, wrist jitter at most 0.02 sw.
    - `sitting` otherwise.

    Confidence grows from 0.5 when a label appears to 1.0 once it has held for 3 s.
    """

    def __init__(self) -> None:
        self._samples: deque[tuple[float, np.ndarray | None]] = deque()
        self._last_seen_ts: float | None = None
        self._label: Activity = "absent"
        self._since_ts: float | None = None
        self._baseline: tuple[float, float] | None = None

    def update(self, pose: PoseObservation, head_pitch_deg: float | None) -> tuple[Activity, float]:
        """Adds one pose observation and returns the current activity and its confidence.

        Args:
            pose: The latest pose observation.
            head_pitch_deg: The latest head pitch, positive down, or None without a face.
        """
        ts = pose.ts
        points = None if pose.keypoints is None else np.array(pose.keypoints)
        self._samples.append((ts, points))
        while self._samples[0][0] < ts - WINDOW_S:
            self._samples.popleft()
        label = self._classify(ts, points, head_pitch_deg)
        if points is not None:
            self._last_seen_ts = ts
        if label != self._label or self._since_ts is None:
            self._label, self._since_ts = label, ts
        if label in DESK and points is not None and (points[SHOULDERS, 2] > VISIBLE).all():
            self._baseline = self._desk_baseline()
        return label, 0.5 + 0.5 * min(1.0, (ts - self._since_ts) / WINDOW_S)

    def _classify(self, ts: float, points: np.ndarray | None, pitch: float | None) -> Activity:
        if points is None:
            if self._last_seen_ts is None or ts - self._last_seen_ts >= ABSENT_S:
                return "absent"
            return self._label
        if self._walking_away(ts, points):
            return "walking_away"
        visible = points[:, 2] > VISIBLE
        if not visible[SHOULDERS].all():
            return "sitting"
        xy = points[:, :2]
        sw = float(np.linalg.norm(xy[SHOULDERS[0]] - xy[SHOULDERS[1]]))
        shoulder_y = xy[SHOULDERS, 1].mean()
        if visible[HIPS + KNEES].all():
            torso = xy[HIPS, 1].mean() - shoulder_y
            if xy[KNEES, 1].mean() - xy[HIPS, 1].mean() > STAND_THIGH_TORSO * torso:
                return "standing"
        wrists_visible = bool(visible[WRISTS].all())
        if self._near_ear(xy, visible, sw):
            return "on_phone"
        if (
            wrists_visible
            and pitch is not None
            and pitch > PHONE_PITCH_DEG
            and np.linalg.norm(xy[WRISTS[0]] - xy[WRISTS[1]]) < NEAR_SW * sw
            and (xy[WRISTS, 1] > xy[NOSE, 1]).all()
        ):
            return "on_phone"
        jitter, speed = self._wrist_motion(sw)
        if speed > GESTURE_SW_PER_S:
            return "gesturing"
        forearms = xy[WRISTS] - xy[ELBOWS]
        forearm_deg = np.degrees(np.arctan2(np.abs(forearms[:, 1]), np.abs(forearms[:, 0])))
        on_desk = (
            wrists_visible
            and bool((xy[WRISTS, 1] > shoulder_y).all())
            and bool(visible[ELBOWS].all())
            and bool((forearm_deg < FOREARM_DEG).all())
        )
        if self._baseline is not None and not on_desk:
            base_sw, base_nose_y = self._baseline
            narrower = sw < LEAN_WIDTH_RATIO * base_sw
            if narrower and base_nose_y - xy[NOSE, 1] > LEAN_RISE_SW * base_sw:
                return "leaning_back"
        if (
            on_desk
            and jitter > JITTER_SW
            and pitch is not None
            and TYPING_PITCH_DEG[0] <= pitch <= TYPING_PITCH_DEG[1]
        ):
            return "typing"
        if pitch is not None and pitch > READING_PITCH_DEG and jitter <= JITTER_SW:
            return "reading"
        return "sitting"

    def _walking_away(self, ts: float, points: np.ndarray) -> bool:
        earlier = next(p for t, p in self._samples if t >= ts - WALK_S and p is not None)
        (x0, y0), (x1, y1) = self._box(points)
        (e0, f0), (e1, f1) = self._box(earlier)
        centre_x = (x0 + x1) / 2
        shrunk = (x1 - x0) * (y1 - y0) < (1 - WALK_SHRINK) * (e1 - e0) * (f1 - f0)
        return shrunk or centre_x < EDGE or centre_x > 1 - EDGE

    @staticmethod
    def _box(points: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        xy = points[points[:, 2] > VISIBLE, :2]
        return xy.min(axis=0), xy.max(axis=0)

    @staticmethod
    def _near_ear(xy: np.ndarray, visible: np.ndarray, sw: float) -> bool:
        wrists = [w for w in WRISTS if visible[w]]
        ears = [e for e in EARS if visible[e]]
        return any(np.linalg.norm(xy[w] - xy[e]) < NEAR_SW * sw for w in wrists for e in ears)

    def _wrist_motion(self, sw: float) -> tuple[float, float]:
        tracked = [
            (t, p[WRISTS, :2])
            for t, p in self._samples
            if p is not None and (p[WRISTS, 2] > VISIBLE).all()
        ]
        if len(tracked) < 2:
            return 0.0, 0.0
        times = np.array([t for t, _ in tracked])
        track = np.array([w for _, w in tracked])
        jitter = np.linalg.norm(track.std(axis=0), axis=1).mean() / sw if len(tracked) >= 3 else 0.0
        steps = np.linalg.norm(np.diff(track, axis=0), axis=2).mean(axis=1)
        speed = (steps / np.diff(times)).mean() / sw
        return float(jitter), float(speed)

    def _desk_baseline(self) -> tuple[float, float]:
        seated = [
            p for _, p in self._samples if p is not None and (p[SHOULDERS, 2] > VISIBLE).all()
        ]
        widths = [np.linalg.norm(p[SHOULDERS[0], :2] - p[SHOULDERS[1], :2]) for p in seated]
        return float(np.mean(widths)), float(np.mean([p[NOSE, 1] for p in seated]))
