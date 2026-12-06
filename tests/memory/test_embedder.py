import mlx_embeddings
import numpy as np
import pytest

from jarvis.config import JarvisConfig
from jarvis.memory.embedder import CLASSIFICATION, EMBED_MODEL, EMBED_SNAPSHOT, Embedder


class StubTokenizer:
    """Tokenizes any texts into empty inputs."""

    def __call__(self, texts, **_):
        """Returns empty model inputs."""
        return {"input_ids": None, "attention_mask": None}


class StubModel:
    """Embeds any input as one zero vector."""

    def __call__(self, input_ids, attention_mask):
        """Returns one 768-d zero embedding."""
        return type("Output", (), {"text_embeds": [[0.0] * 768]})()


def test_the_pinned_snapshot_is_preferred_when_present(
    monkeypatch: pytest.MonkeyPatch, tmp_path
):
    snapshot = tmp_path / EMBED_SNAPSHOT
    snapshot.mkdir(parents=True)
    loaded = []

    def load(source):
        loaded.append(source)
        return StubModel(), StubTokenizer()

    monkeypatch.setattr(mlx_embeddings, "load", load)
    Embedder(EMBED_MODEL, tmp_path).load()
    assert loaded == [str(snapshot)]


@pytest.mark.models
def test_gemma_embeddings_are_unit_vectors_that_rank_related_text_first(config: JarvisConfig):
    """The 768 dimensions of EmbeddingGemma-300M, as unit vectors that rank related text first."""
    embedder = Embedder(config.memory.embed_model, config.paths.models_dir)
    vectors = embedder.embed_texts(
        [
            CLASSIFICATION + "What tea does Alex drink in the morning?",
            CLASSIFICATION + "Alex drinks green tea every morning.",
            CLASSIFICATION + "The train to Hamburg leaves at noon.",
        ]
    )
    assert vectors.shape == (3, 768)
    assert vectors.dtype == np.float32
    assert np.linalg.norm(vectors, axis=1) == pytest.approx([1.0, 1.0, 1.0], abs=1e-5)
    query, related, unrelated = vectors
    assert related @ query > unrelated @ query
