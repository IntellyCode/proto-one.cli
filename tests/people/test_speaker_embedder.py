import numpy as np
import pytest

from jarvis.config import JarvisConfig
from jarvis.people.speaker_embedder import MODEL_FILE, SpeakerEmbedder


@pytest.mark.models
def test_embeds_a_synthetic_signal_to_a_unit_vector(base_config: JarvisConfig):
    embedder = SpeakerEmbedder(base_config.paths.models_dir / MODEL_FILE)
    t = np.arange(3 * 16000) / 16000
    samples = (0.3 * np.sin(2 * np.pi * 180 * t)).astype(np.float32)
    vector = embedder.embed(samples)
    assert vector.shape == (512,)
    assert vector.dtype == np.float32
    assert np.linalg.norm(vector) == pytest.approx(1.0, abs=1e-5)


@pytest.mark.models
def test_a_clip_of_any_length_embeds_like_its_whole(base_config: JarvisConfig):
    embedder = SpeakerEmbedder(base_config.paths.models_dir / MODEL_FILE)
    t = np.arange(8 * 16000) / 16000
    pitch = 120 + 15 * np.sin(2 * np.pi * 3 * t)
    phase = 2 * np.pi * np.cumsum(pitch) / 16000
    samples = sum(np.sin(k * phase) / k for k in range(1, 12)).astype(np.float32) * 0.1
    whole = embedder.embed(samples)
    for seconds in (1.0, 2.5, 3.0, 4.5, 6.5):
        assert embedder.embed(samples[: int(seconds * 16000)]) @ whole > 0.7
