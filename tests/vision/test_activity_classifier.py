from jarvis.vision.activity_classifier import ActivityClassifier
from jarvis.vision.pose_observation import PoseObservation

T0 = 1_762_400_000.0
HZ = 3
SEATED = {
    0: (0.50, 0.35),
    7: (0.44, 0.33),
    8: (0.56, 0.33),
    11: (0.38, 0.55),
    12: (0.62, 0.55),
    13: (0.33, 0.75),
    14: (0.67, 0.75),
    15: (0.42, 0.78),
    16: (0.58, 0.78),
}


def keypoints(points: dict[int, tuple[float, float]]) -> list[tuple[float, float, float]]:
    return [(*points[i], 0.99) if i in points else (0.5, 0.5, 0.0) for i in range(33)]


def scaled(points: dict, factor: float, shift_y: float = 0.0) -> dict:
    return {
        i: (0.5 + (x - 0.5) * factor, 0.55 + (y - 0.55) * factor - shift_y)
        for i, (x, y) in points.items()
    }


def feed(classifier, poses, start: int = 0, pitch: float | None = 20.0):
    result = None
    for i, points in enumerate(poses, start):
        pose = PoseObservation(
            ts=T0 + i / HZ,
            n_people=0 if points is None else 1,
            keypoints=None if points is None else keypoints(points),
        )
        result = classifier.update(pose, pitch)
    return result


def test_typing_from_jittering_wrists_on_the_desk():
    poses = []
    for i in range(10):
        dx = 0.02 if i % 2 else -0.02
        poses.append({**SEATED, 15: (0.42 + dx, 0.78), 16: (0.58 + dx, 0.78)})
    label, conf = feed(ActivityClassifier(), poses)
    assert label == "typing"
    assert 0.5 <= conf <= 1.0


def test_reading_from_still_wrists_and_lowered_head():
    assert feed(ActivityClassifier(), [SEATED] * 10) == ("reading", 1.0)


def test_sitting_with_head_level():
    assert feed(ActivityClassifier(), [SEATED] * 10, pitch=0.0)[0] == "sitting"


def test_on_phone_from_wrist_at_ear():
    phone = {**SEATED, 14: (0.66, 0.50), 16: (0.57, 0.36)}
    assert feed(ActivityClassifier(), [phone] * 6)[0] == "on_phone"


def test_leaning_back_against_desk_baseline():
    classifier = ActivityClassifier()
    assert feed(classifier, [SEATED] * 9)[0] == "reading"
    lean = {i: p for i, p in scaled(SEATED, 0.85, shift_y=0.08).items() if i not in (15, 16)}
    assert feed(classifier, [lean] * 6, start=9, pitch=-5.0)[0] == "leaning_back"


def test_absent_after_two_seconds_without_a_person():
    classifier = ActivityClassifier()
    feed(classifier, [SEATED] * 3)
    assert feed(classifier, [None] * 3, start=3)[0] == "reading"
    assert feed(classifier, [None] * 4, start=6)[0] == "absent"


def test_absent_before_anyone_is_seen():
    assert feed(ActivityClassifier(), [None])[0] == "absent"


def test_walking_away_from_shrinking_box():
    classifier = ActivityClassifier()
    feed(classifier, [SEATED] * 3)
    shrinking = [scaled(SEATED, 0.85**k) for k in range(1, 4)]
    assert feed(classifier, shrinking, start=3)[0] == "walking_away"


def test_walking_away_when_leaving_the_frame_edge():
    classifier = ActivityClassifier()
    feed(classifier, [SEATED] * 3)
    edge = {i: (x + 0.45, y) for i, (x, y) in SEATED.items()}
    assert feed(classifier, [edge], start=3)[0] == "walking_away"
