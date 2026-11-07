import time
from pathlib import Path

import numpy as np
import onnxruntime
import pytest

from jarvis.turns import smart_turn_model
from jarvis.turns.smart_turn_model import MODEL_FILE, SmartTurnModel

MODELS_DIR = Path(__file__).parents[2] / "models"
RATE = 16_000


class StubSession:
    """ONNX session that records its options and feeds and returns 0.73."""

    def __init__(self, path: str, sess_options: onnxruntime.SessionOptions, providers: list[str]):
        self.path = path
        self.options = sess_options
        self.providers = providers
        self.feeds: list[dict[str, np.ndarray]] = []
        StubSession.last = self

    def run(self, outputs: None, feeds: dict[str, np.ndarray]) -> list[np.ndarray]:
        """Records the feeds."""
        self.feeds.append(feeds)
        return [np.array([[0.73]], np.float32)]


def test_probability_feeds_log_mel_features_on_configured_threads(monkeypatch):
    monkeypatch.setattr(smart_turn_model.onnxruntime, "InferenceSession", StubSession)
    model = SmartTurnModel(Path("models") / MODEL_FILE, threads=4)
    probability = model.probability(np.zeros(RATE, np.float32))
    session = StubSession.last
    (feeds,) = session.feeds
    assert probability == pytest.approx(0.73)
    assert feeds["input_features"].shape == (1, 80, 800)
    assert feeds["input_features"].dtype == np.float32
    assert session.options.intra_op_num_threads == 4
    assert session.options.inter_op_num_threads == 1
    assert session.path.endswith(MODEL_FILE)


@pytest.mark.models
def test_published_model_scores_generated_audio_in_unit_range():
    path = MODELS_DIR / MODEL_FILE
    if not path.exists():
        from huggingface_hub import hf_hub_download

        hf_hub_download("pipecat-ai/smart-turn-v3", MODEL_FILE, local_dir=MODELS_DIR)
    model = SmartTurnModel(path, threads=4)
    t = np.arange(3 * RATE) / RATE
    falling = (0.3 * np.sin(2 * np.pi * (220 - 40 * t) * t) * np.exp(-t)).astype(np.float32)
    clips = {"silence 8 s": np.zeros(8 * RATE, np.float32), "falling tone 3 s": falling}
    for name, audio in clips.items():
        model.probability(audio)
        started = time.perf_counter()
        probabilities = [model.probability(audio) for _ in range(10)]
        elapsed_ms = (time.perf_counter() - started) * 100
        print(f"smart turn {name}: p={probabilities[0]:.3f}, {elapsed_ms:.1f} ms per call")
        assert 0.0 <= probabilities[0] <= 1.0
