from pydantic import BaseModel


class PoseObservation(BaseModel):
    """The largest person found in one frame.

    `keypoints` holds the 33 MediaPipe pose landmarks as `(x, y, visibility)`, with x and y
    normalised to the frame; it is None when `n_people` is 0.
    """

    ts: float
    n_people: int
    keypoints: list[tuple[float, float, float]] | None = None
