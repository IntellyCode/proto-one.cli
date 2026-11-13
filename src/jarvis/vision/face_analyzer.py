from pathlib import Path

import mediapipe as mp
import numpy as np
from mediapipe.tasks.python import BaseOptions, vision

from jarvis.vision.blendshapes import euler_angles_deg, iris_offset
from jarvis.vision.face_observation import FaceObservation


class FaceAnalyzer:
    """MediaPipe Face Landmarker in VIDEO mode, up to 2 faces, with blendshapes and head matrix.

    Each call reports the largest face by landmark box area.
    """

    def __init__(self, model_path: Path) -> None:
        options = vision.FaceLandmarkerOptions(
            base_options=BaseOptions(model_asset_path=str(model_path)),
            running_mode=vision.RunningMode.VIDEO,
            num_faces=2,
            output_face_blendshapes=True,
            output_facial_transformation_matrixes=True,
        )
        self._landmarker = vision.FaceLandmarker.create_from_options(options)
        self._last_ms = -1

    def analyze(self, rgb: np.ndarray, ts: float) -> FaceObservation:
        """Returns the largest face in the 640x480 RGB frame `rgb` captured at `ts`."""
        self._last_ms = max(self._last_ms + 1, int(ts * 1000))
        image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)
        result = self._landmarker.detect_for_video(image, self._last_ms)
        if not result.face_landmarks:
            return FaceObservation(ts=ts, n_faces=0)
        h, w = rgb.shape[:2]
        faces = [np.array([(p.x * w, p.y * h) for p in face]) for face in result.face_landmarks]
        i = int(np.argmax([np.ptp(f[:, 0]) * np.ptp(f[:, 1]) for f in faces]))
        yaw, pitch, _ = euler_angles_deg(np.asarray(result.facial_transformation_matrixes[i]))
        (x0, y0), (x1, y1) = faces[i].min(axis=0), faces[i].max(axis=0)
        return FaceObservation(
            ts=ts,
            n_faces=len(faces),
            blendshapes={c.category_name: c.score for c in result.face_blendshapes[i]},
            head_yaw_deg=yaw,
            head_pitch_deg=pitch,
            iris_offset=iris_offset(faces[i]),
            face_box=(int(x0), int(y0), int(x1), int(y1)),
        )

    def close(self) -> None:
        """Releases the landmarker."""
        self._landmarker.close()
