import time

import numpy as np
import pytest

from jarvis.vision.pose_analyzer import PoseAnalyzer


@pytest.mark.models
def test_blank_frame_has_no_person(vision_models_dir):
    analyzer = PoseAnalyzer(vision_models_dir / "pose_landmarker_lite.task")
    rgb = np.zeros((480, 640, 3), dtype=np.uint8)
    ts = time.time()
    observations = [analyzer.analyze(rgb, ts + i / 3) for i in range(3)]
    analyzer.close()
    assert all(o.n_people == 0 and o.keypoints is None for o in observations)
