import numpy as np
import pytest

from jarvis.config import JarvisConfig
from jarvis.memory.embedder import Embedder


@pytest.mark.models
async def test_nomic_embeddings_are_unit_vectors_that_rank_related_text_first(
    config: JarvisConfig,
):
    embedder = Embedder(config.memory.embed_model, None)
    query = await embedder.query("What tea does Denis drink in the morning?")
    documents = await embedder.documents(
        ["Denis drinks green tea every morning.", "The train to Hamburg leaves at noon."]
    )
    assert query.shape == (config.memory.embed_dim,)
    assert documents.shape == (2, config.memory.embed_dim)
    assert query.dtype == np.float32
    assert np.linalg.norm(documents, axis=1) == pytest.approx([1.0, 1.0], abs=1e-5)
    related, unrelated = documents @ query
    assert related > unrelated
