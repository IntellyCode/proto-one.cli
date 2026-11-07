"""Pure mappings from MediaPipe Face Landmarker outputs to `FaceFrame` fields and head angles."""

import math

import numpy as np

EYES = ((33, 133, 468), (362, 263, 473))


def face_frame_fields(scores: dict[str, float]) -> dict[str, float]:
    """Maps the 52 MediaPipe blendshape scores to the action-unit fields of `FaceFrame`.

    Args:
        scores: Blendshape category name to score in 0..1.

    Returns:
        The six `FaceFrame` blendshape fields keyed by field name.
    """
    return {
        "jaw_open": scores["jawOpen"],
        "brow_lowerer": (scores["browDownLeft"] + scores["browDownRight"]) / 2,
        "eyes_closed": (scores["eyeBlinkLeft"] + scores["eyeBlinkRight"]) / 2,
        "lip_corner_pull": (scores["mouthSmileLeft"] + scores["mouthSmileRight"]) / 2,
        "upper_lip_raiser": (scores["mouthUpperUpLeft"] + scores["mouthUpperUpRight"]) / 2,
        "mouth_funnel_or_pucker": max(scores["mouthFunnel"], scores["mouthPucker"]),
    }


def euler_angles_deg(matrix: np.ndarray) -> tuple[float, float, float]:
    """Decomposes the rotation of a facial transformation matrix into yaw, pitch and roll.

    The rotation is read as `Rz(roll) @ Ry(yaw) @ Rx(pitch)` in the camera frame (x right, y up,
    z toward the viewer). Positive yaw turns the face toward the image's right edge and positive
    pitch tilts it down.

    Args:
        matrix: 4x4 facial transformation matrix (or its 3x3 rotation block).

    Returns:
        `(yaw_deg, pitch_deg, roll_deg)`.
    """
    r = matrix[:3, :3]
    pitch = math.atan2(r[2, 1], r[2, 2])
    yaw = math.atan2(-r[2, 0], math.hypot(r[2, 1], r[2, 2]))
    roll = math.atan2(r[1, 0], r[0, 0])
    return math.degrees(yaw), math.degrees(pitch), math.degrees(roll)


def iris_offset(points: np.ndarray) -> tuple[float, float]:
    """Returns the mean iris displacement from the eye centre, in units of eye width.

    Each eye's centre is the midpoint of its two corner landmarks; x grows toward the image's
    right edge and y toward its bottom edge.

    Args:
        points: The 478 face landmarks in pixel coordinates, shape (478, 2).
    """
    offsets = [
        (points[iris] - (points[a] + points[b]) / 2) / np.linalg.norm(points[b] - points[a])
        for a, b, iris in EYES
    ]
    x, y = np.mean(offsets, axis=0)
    return float(x), float(y)
