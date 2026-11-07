from pydantic import BaseModel

from jarvis.contracts.literals import Gaze


class FaceFrame(BaseModel):
    """One camera frame's face measurements; blendshape scores lie in 0..1."""

    ts: float
    face_present: bool
    gaze: Gaze | None
    gaze_conf: float
    head_yaw_deg: float | None
    head_pitch_deg: float | None
    jaw_open: float | None
    brow_lowerer: float | None
    eyes_closed: float | None
    lip_corner_pull: float | None
    upper_lip_raiser: float | None
    mouth_funnel_or_pucker: float | None
