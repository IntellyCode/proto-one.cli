from pathlib import Path

import cv2
import numpy as np
import onnxruntime as ort

from jarvis.contracts.records.expression import Expression

LABELS = ["anger", "contempt", "disgust", "fear", "happiness", "neutral", "sadness", "surprise"]
MIN_FACE_PX = 60
SIZE = 224
MEAN = np.array([0.485, 0.456, 0.406], dtype=np.float32)
STD = np.array([0.229, 0.224, 0.225], dtype=np.float32)
NO_AFFECT = Expression(top_label=None, valence=None, arousal=None, conf=0.0)


class AffectAnalyzer:
    """EmotiEffLib `enet_b0_8_va_mtl` ONNX on the face crop: 8 AffectNet classes, valence, arousal.

    The model's valence lies in -1..1 and is clipped there; its arousal in -1..1 is rescaled to
    0..1. Confidence is the softmax probability of the top class. A disabled analyzer, a missing
    face, or a face box under 60 px yields an expression with confidence 0.
    """

    def __init__(self, model_path: Path, enabled: bool) -> None:
        self._session = (
            ort.InferenceSession(str(model_path), providers=["CPUExecutionProvider"])
            if enabled
            else None
        )

    def close(self) -> None:
        """Drops the ONNX session; `analyze` then yields `NO_AFFECT`."""
        self._session = None

    def analyze(self, rgb: np.ndarray, face_box: tuple[int, int, int, int] | None) -> Expression:
        """Returns the affect of the face inside `face_box` `(x0, y0, x1, y1)` of the RGB frame."""
        if self._session is None or face_box is None:
            return NO_AFFECT
        x0, y0, x1, y1 = face_box
        if min(x1 - x0, y1 - y0) < MIN_FACE_PX:
            return NO_AFFECT
        crop = rgb[max(y0, 0) : y1, max(x0, 0) : x1]
        x = (cv2.resize(crop, (SIZE, SIZE)).astype(np.float32) / 255 - MEAN) / STD
        scores = self._session.run(None, {"input": x.transpose(2, 0, 1)[np.newaxis]})[0][0]
        logits = scores[: len(LABELS)]
        probs = np.exp(logits - logits.max())
        probs /= probs.sum()
        top = int(np.argmax(probs))
        return Expression(
            top_label=LABELS[top],
            valence=float(np.clip(scores[-2], -1.0, 1.0)),
            arousal=float(np.clip((scores[-1] + 1) / 2, 0.0, 1.0)),
            conf=float(probs[top]),
        )
