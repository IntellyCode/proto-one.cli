import pytest

from jarvis.config.vision_config import VisionConfig
from jarvis.vision.gaze_classifier import GazeClassifier

CONFIG = VisionConfig(
    enabled=True,
    camera_index=0,
    face_hz=15,
    pose_hz=3,
    affect_hz=2,
    screen_cone_deg=(25.0, 15.0),
    agent_cone_deg=10.0,
    debounce_s=2.0,
)
CENTRED = (0.0, 0.0)


@pytest.fixture
def classifier() -> GazeClassifier:
    return GazeClassifier(CONFIG)


def test_straight_at_camera_is_agent_with_full_confidence(classifier):
    assert classifier.classify(0.0, 0.0, CENTRED) == ("agent", 1.0)


@pytest.mark.parametrize(
    ("yaw", "pitch", "gaze"),
    [
        (9.9, 0.0, "agent"),
        (10.1, 0.0, "screen"),
        (6.0, 8.0, "agent"),
        (24.9, 0.0, "screen"),
        (25.1, 0.0, "away"),
        (0.0, 14.9, "screen"),
        (0.0, -15.1, "away"),
        (-24.9, 14.9, "screen"),
    ],
)
def test_classes_at_cone_boundaries(classifier, yaw, pitch, gaze):
    label, conf = classifier.classify(yaw, pitch, CENTRED)
    assert label == gaze
    assert conf == pytest.approx(0.5, abs=0.02)


def test_confidence_grows_with_margin(classifier):
    assert classifier.classify(40.0, 0.0, CENTRED) == ("away", 1.0)
    assert classifier.classify(12.5, 0.0, CENTRED)[1] == pytest.approx(0.75)


def test_iris_offset_adds_eye_rotation(classifier):
    assert classifier.classify(20.0, 0.0, CENTRED)[0] == "screen"
    assert classifier.classify(20.0, 0.0, (-0.14, 0.0))[0] == "agent"
    assert classifier.classify(0.0, 0.0, (0.0, 0.2))[0] == "away"
