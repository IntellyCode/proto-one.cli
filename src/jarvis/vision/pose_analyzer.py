from pathlib import Path

import mediapipe as mp
import numpy as np
from mediapipe.tasks.python import BaseOptions, vision

from jarvis.vision.pose_observation import PoseObservation


class PoseAnalyzer:
    """MediaPipe Pose Landmarker lite in VIDEO mode, up to 2 people.

    Each call reports the largest person by keypoint box area.
    """

    def __init__(self, model_path: Path) -> None:
        options = vision.PoseLandmarkerOptions(
            base_options=BaseOptions(model_asset_path=str(model_path)),
            running_mode=vision.RunningMode.VIDEO,
            num_poses=2,
        )
        self._landmarker = vision.PoseLandmarker.create_from_options(options)
        self._last_ms = -1

    def analyze(self, rgb: np.ndarray, ts: float) -> PoseObservation:
        """Returns the largest person in the RGB frame `rgb` captured at `ts`."""
        self._last_ms = max(self._last_ms + 1, int(ts * 1000))
        image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)
        result = self._landmarker.detect_for_video(image, self._last_ms)
        if not result.pose_landmarks:
            return PoseObservation(ts=ts, n_people=0)
        poses = [[(p.x, p.y, p.visibility) for p in pose] for pose in result.pose_landmarks]
        areas = [np.ptp([p[0] for p in pose]) * np.ptp([p[1] for p in pose]) for pose in poses]
        return PoseObservation(ts=ts, n_people=len(poses), keypoints=poses[int(np.argmax(areas))])

    def close(self) -> None:
        """Releases the landmarker."""
        self._landmarker.close()
