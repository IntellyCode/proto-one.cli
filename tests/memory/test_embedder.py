import fastembed
import numpy as np
import pytest

from jarvis.config import JarvisConfig
from jarvis.memory.embedder import EMBED_REVISION, Embedder


class CountingModel:
    """Stands in for `Embedder._embed`: records each batch, one fixed unit vector per text."""

    def __init__(self):
        self.batches: list[list[str]] = []

    def __call__(self, texts: list[str]) -> np.ndarray:
        """Records `texts` and returns their vectors."""
        self.batches.append(list(texts))
        vectors = np.zeros((len(texts), 4), dtype=np.float32)
        for row, text in enumerate(texts):
            vectors[row, len(text) % 4] = 1.0
        return vectors


@pytest.fixture
def model() -> CountingModel:
    return CountingModel()


@pytest.fixture
def embedder(monkeypatch, model: CountingModel) -> Embedder:
    embedder = Embedder("unused", None)
    monkeypatch.setattr(embedder, "_embed", model)
    return embedder


async def test_documents_return_one_row_per_text_in_order(embedder, model):
    vectors = await embedder.documents(["a", "bb", "ccc"])
    assert vectors.shape == (3, 4)
    assert vectors.dtype == np.float32
    assert vectors.tolist() == [
        [0.0, 0.0, 1.0, 0.0],
        [0.0, 0.0, 0.0, 1.0],
        [1.0, 0.0, 0.0, 0.0],
    ]
    assert vectors.tolist() == model(
        ["search_document: a", "search_document: bb", "search_document: ccc"]
    ).tolist()


async def test_query_sends_the_search_query_prefix(embedder, model):
    vector = await embedder.query("tea")
    assert model.batches == [["search_query: tea"]]
    assert vector.shape == (4,)
    assert vector.dtype == np.float32
    assert vector.tolist() == [0.0, 1.0, 0.0, 0.0]


async def test_a_text_embedded_twice_runs_the_model_once(embedder, model):
    first = await embedder.query("tea")
    second = await embedder.query("tea")
    await embedder.documents(["train"])
    await embedder.documents(["train"])
    assert model.batches == [["search_query: tea"], ["search_document: train"]]
    assert second is first


async def test_documents_embed_only_the_missing_texts_in_one_batch(embedder, model):
    await embedder.documents(["a", "bb"])
    vectors = await embedder.documents(["ccc", "a", "dddd", "ccc", "bb"])
    assert model.batches == [
        ["search_document: a", "search_document: bb"],
        ["search_document: ccc", "search_document: dddd"],
    ]
    expected = model([f"search_document: {text}" for text in ["ccc", "a", "dddd", "ccc", "bb"]])
    assert vectors.tolist() == expected.tolist()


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
