import time

import numpy as np
import pytest

from jarvis.vision.face_analyzer import FaceAnalyzer


@pytest.mark.models
def test_blank_frame_has_no_face(vision_models_dir):
    analyzer = FaceAnalyzer(vision_models_dir / "face_landmarker.task")
    rgb = np.zeros((480, 640, 3), dtype=np.uint8)
    ts = time.time()
    observations = [analyzer.analyze(rgb, ts + i / 15) for i in range(5)]
    analyzer.close()
    assert all(o.n_faces == 0 and o.face_box is None for o in observations)
