import math

import numpy as np
import pytest

from jarvis.vision.blendshapes import euler_angles_deg, face_frame_fields, iris_offset


def rotation(yaw_deg: float, pitch_deg: float, roll_deg: float) -> np.ndarray:
    y, p, r = (math.radians(a) for a in (yaw_deg, pitch_deg, roll_deg))
    rx = np.array([[1, 0, 0], [0, math.cos(p), -math.sin(p)], [0, math.sin(p), math.cos(p)]])
    ry = np.array([[math.cos(y), 0, math.sin(y)], [0, 1, 0], [-math.sin(y), 0, math.cos(y)]])
    rz = np.array([[math.cos(r), -math.sin(r), 0], [math.sin(r), math.cos(r), 0], [0, 0, 1]])
    matrix = np.eye(4)
    matrix[:3, :3] = rz @ ry @ rx
    matrix[:3, 3] = (1.0, -2.0, -40.0)
    return matrix


def test_face_frame_fields_maps_blendshapes():
    scores = {
        "_neutral": 0.0,
        "jawOpen": 0.4,
        "browDownLeft": 0.2,
        "browDownRight": 0.4,
        "eyeBlinkLeft": 0.9,
        "eyeBlinkRight": 0.7,
        "mouthSmileLeft": 0.1,
        "mouthSmileRight": 0.3,
        "mouthUpperUpLeft": 0.0,
        "mouthUpperUpRight": 0.2,
        "mouthFunnel": 0.05,
        "mouthPucker": 0.25,
    }
    assert face_frame_fields(scores) == pytest.approx(
        {
            "jaw_open": 0.4,
            "brow_lowerer": 0.3,
            "eyes_closed": 0.8,
            "lip_corner_pull": 0.2,
            "upper_lip_raiser": 0.1,
            "mouth_funnel_or_pucker": 0.25,
        }
    )


def test_identity_matrix_has_zero_angles():
    assert euler_angles_deg(np.eye(4)) == pytest.approx((0.0, 0.0, 0.0), abs=1e-9)


@pytest.mark.parametrize(
    "angles", [(20.0, 0.0, 0.0), (0.0, 15.0, 0.0), (0.0, 0.0, -10.0), (-30.0, 12.0, 5.0)]
)
def test_euler_angles_recover_composed_rotation(angles):
    assert euler_angles_deg(rotation(*angles)) == pytest.approx(angles, abs=1e-9)


def test_positive_yaw_turns_forward_axis_right_and_positive_pitch_down():
    forward_yaw = rotation(20.0, 0.0, 0.0)[:3, :3] @ np.array([0, 0, 1])
    forward_pitch = rotation(0.0, 20.0, 0.0)[:3, :3] @ np.array([0, 0, 1])
    assert forward_yaw[0] > 0
    assert forward_pitch[1] < 0


def test_iris_offset_is_zero_for_centred_irises_and_scales_with_eye_width():
    points = np.zeros((478, 2))
    points[33], points[133] = (100.0, 200.0), (140.0, 200.0)
    points[362], points[263] = (180.0, 200.0), (220.0, 200.0)
    points[468], points[473] = (120.0, 200.0), (200.0, 200.0)
    assert iris_offset(points) == pytest.approx((0.0, 0.0))
    points[468], points[473] = (124.0, 202.0), (204.0, 202.0)
    assert iris_offset(points) == pytest.approx((0.1, 0.05))
