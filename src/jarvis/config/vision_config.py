from pydantic import BaseModel


class VisionConfig(BaseModel):
    """Camera, model rates, gaze cones and state debounce settings."""

    enabled: bool
    camera_index: int
    face_hz: int
    pose_hz: int
    affect_hz: int
    screen_cone_deg: tuple[float, float]
    agent_cone_deg: float
    debounce_s: float
