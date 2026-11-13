import time

import cv2
import numpy as np
import pytest

from jarvis.vision.affect_analyzer import AffectAnalyzer

RGB = np.zeros((480, 640, 3), dtype=np.uint8)


def test_disabled_analyzer_yields_zero_confidence(tmp_path):
    expression = AffectAnalyzer(tmp_path / "absent.onnx", enabled=False).analyze(
        RGB, (200, 100, 400, 300)
    )
    assert expression.conf == 0.0
    assert expression.top_label is None and expression.valence is None


def test_a_closed_analyzer_yields_zero_confidence(tmp_path):
    analyzer = AffectAnalyzer(tmp_path / "absent.onnx", enabled=False)
    analyzer._session = object()
    analyzer.close()
    assert analyzer._session is None
    expression = analyzer.analyze(RGB, (200, 100, 400, 300))
    assert expression.conf == 0.0


@pytest.mark.models
def test_small_or_missing_face_yields_zero_confidence(vision_models_dir):
    analyzer = AffectAnalyzer(vision_models_dir / "enet_b0_8_va_mtl.onnx", enabled=True)
    assert analyzer.analyze(RGB, None).conf == 0.0
    assert analyzer.analyze(RGB, (100, 100, 150, 200)).conf == 0.0


@pytest.mark.models
def test_drawn_face_yields_bounded_affect(vision_models_dir):
    analyzer = AffectAnalyzer(vision_models_dir / "enet_b0_8_va_mtl.onnx", enabled=True)
    rgb = RGB.copy()
    cv2.ellipse(rgb, (320, 240), (90, 120), 0, 0, 360, (220, 180, 150), -1)
    cv2.circle(rgb, (285, 210), 10, (40, 40, 40), -1)
    cv2.circle(rgb, (355, 210), 10, (40, 40, 40), -1)
    cv2.ellipse(rgb, (320, 290), (40, 15), 0, 0, 180, (120, 40, 40), 4)
    analyzer.analyze(rgb, (230, 120, 410, 360))
    start = time.perf_counter()
    expression = analyzer.analyze(rgb, (230, 120, 410, 360))
    assert time.perf_counter() - start < 0.1
    assert expression.top_label is not None
    assert -1.0 <= expression.valence <= 1.0
    assert 0.0 <= expression.arousal <= 1.0
    assert 0.0 < expression.conf <= 1.0
