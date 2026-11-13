import fastembed
import numpy as np
import pytest

from jarvis.config import JarvisConfig
from jarvis.memory.embedder import EMBED_REVISION, Embedder


async def test_no_documents_give_an_empty_array_without_the_model():
    embedder = Embedder("unused", None)
    assert (await embedder.documents([])).shape[0] == 0
    assert embedder._model is None


def test_the_pinned_snapshot_is_preferred_when_present(monkeypatch, tmp_path):
    snapshot = (
        tmp_path / "models--nomic-ai--nomic-embed-text-v1.5" / "snapshots" / EMBED_REVISION
    )
    snapshot.mkdir(parents=True)
    recorded = {}

    class Recorder:
        def __init__(self, model_name, cache_dir, specific_model_path=None):
            recorded["specific_model_path"] = specific_model_path

    monkeypatch.setattr(fastembed, "TextEmbedding", Recorder)
    Embedder("nomic-ai/nomic-embed-text-v1.5", tmp_path).load()
    assert recorded["specific_model_path"] == str(snapshot)


def test_another_model_loads_without_the_nomic_snapshot(monkeypatch, tmp_path):
    snapshot = (
        tmp_path / "models--nomic-ai--nomic-embed-text-v1.5" / "snapshots" / EMBED_REVISION
    )
    snapshot.mkdir(parents=True)
    recorded = {}

    class Recorder:
        def __init__(self, model_name, cache_dir, specific_model_path=None):
            recorded["specific_model_path"] = specific_model_path

    monkeypatch.setattr(fastembed, "TextEmbedding", Recorder)
    Embedder("BAAI/bge-small-en-v1.5", tmp_path).load()
    assert recorded["specific_model_path"] is None


@pytest.mark.models
async def test_nomic_embeddings_are_unit_vectors_that_rank_related_text_first(
    config: JarvisConfig,
):
    """The 768 dimensions of nomic-embed-text-v1.5, as unit vectors that rank related text first."""
    embedder = Embedder(config.memory.embed_model, None)
    query = await embedder.query("What tea does Denis drink in the morning?")
    documents = await embedder.documents(
        ["Denis drinks green tea every morning.", "The train to Hamburg leaves at noon."]
    )
    assert query.shape == (768,)
    assert documents.shape == (2, 768)
    assert query.dtype == np.float32
    assert np.linalg.norm(documents, axis=1) == pytest.approx([1.0, 1.0], abs=1e-5)
    related, unrelated = documents @ query
    assert related > unrelated
