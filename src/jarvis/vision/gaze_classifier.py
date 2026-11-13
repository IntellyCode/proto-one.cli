import math

from jarvis.config.vision_config import VisionConfig
from jarvis.contracts.literals import Gaze

EYEBALL_RADIUS_EYE_WIDTHS = 0.4
CONF_SCALE_DEG = 10.0


class GazeClassifier:
    """Classifies gaze from head angles and iris offset into agent, screen or away.

    The gaze direction is the head yaw and pitch plus the eye-in-head rotation, which is the
    arcsine of the iris offset over the eyeball radius (0.4 eye widths). `agent` is a circular
    cone of `agent_cone_deg` around the camera axis; `screen` is the rectangle of half-angles
    `screen_cone_deg` (horizontal, vertical) around it; everything outside is `away`. Confidence
    is 0.5 on a class boundary and rises by 0.1 per degree of margin, up to 1.
    """

    def __init__(self, config: VisionConfig) -> None:
        self._agent_cone_deg = config.agent_cone_deg
        self._screen_cone_deg = config.screen_cone_deg

    def classify(
        self, yaw_deg: float, pitch_deg: float, iris_offset: tuple[float, float]
    ) -> tuple[Gaze, float]:
        """Returns the gaze class and its confidence in 0.5..1.

        Args:
            yaw_deg: Head yaw, positive toward the image's right edge.
            pitch_deg: Head pitch, positive down.
            iris_offset: Iris displacement from the eye centre in eye widths, (x right, y down).
        """
        yaw = yaw_deg + self._eye_angle_deg(iris_offset[0])
        pitch = pitch_deg + self._eye_angle_deg(iris_offset[1])
        off_axis = math.hypot(yaw, pitch)
        screen_x, screen_y = self._screen_cone_deg
        if off_axis <= self._agent_cone_deg:
            gaze: Gaze = "agent"
            margin = self._agent_cone_deg - off_axis
        elif abs(yaw) <= screen_x and abs(pitch) <= screen_y:
            gaze = "screen"
            inside_agent = off_axis - self._agent_cone_deg
            margin = min(inside_agent, screen_x - abs(yaw), screen_y - abs(pitch))
        else:
            gaze = "away"
            margin = max(abs(yaw) - screen_x, abs(pitch) - screen_y)
        return gaze, min(1.0, 0.5 + margin / CONF_SCALE_DEG)

    @staticmethod
    def _eye_angle_deg(offset: float) -> float:
        return math.degrees(math.asin(max(-1.0, min(1.0, offset / EYEBALL_RADIUS_EYE_WIDTHS))))
