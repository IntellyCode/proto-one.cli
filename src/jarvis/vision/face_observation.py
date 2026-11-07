from pydantic import BaseModel


class FaceObservation(BaseModel):
    """The largest face found in one frame, with the measurements the gaze rules need.

    `face_box` is `(x0, y0, x1, y1)` in pixels. Every measurement is None when `n_faces` is 0.
    """

    ts: float
    n_faces: int
    blendshapes: dict[str, float] | None = None
    head_yaw_deg: float | None = None
    head_pitch_deg: float | None = None
    iris_offset: tuple[float, float] | None = None
    face_box: tuple[int, int, int, int] | None = None
