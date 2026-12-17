import asyncio
import threading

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


class RecordingEmbedder(Embedder):
    """Embedder whose model step records its thread and holds the worker until `release` is set."""

    def __init__(self, held: bool = False):
        super().__init__("stub", None)
        self.entered = threading.Event()
        self.release = threading.Event()
        if not held:
            self.release.set()
        self.threads: list[str] = []
        self.active = 0
        self.most_active = 0
        self.calls = 0

    def _load(self) -> None:
        self._model = object()

    def _embed(self, texts: list[str]) -> np.ndarray:
        self.threads.append(threading.current_thread().name)
        self.calls += 1
        self.active += 1
        self.most_active = max(self.most_active, self.active)
        self.entered.set()
        assert self.release.wait(timeout=5)
        self.active -= 1
        return np.zeros((len(texts), 4), dtype=np.float32)


async def test_embed_and_embed_texts_run_on_the_embedders_thread():
    embedder = RecordingEmbedder()
    await embedder.embed(["a"])
    await asyncio.to_thread(embedder.embed_texts, ["b"])
    embedder.close()
    assert len(embedder.threads) == 2
    assert all(name.startswith("embedder") for name in embedder.threads)
    assert len(set(embedder.threads)) == 1


async def test_an_async_embed_and_a_sync_embed_texts_issued_together_run_one_after_the_other():
    embedder = RecordingEmbedder(held=True)
    calls = asyncio.gather(
        embedder.embed(["a"]),
        asyncio.to_thread(embedder.embed_texts, ["b"]),
        embedder.embed(["c"]),
    )
    assert await asyncio.to_thread(embedder.entered.wait, 5)
    embedder.release.set()
    await calls
    embedder.close()
    assert embedder.calls == 3
    assert embedder.most_active == 1


def test_a_call_on_the_worker_thread_runs_inline():
    embedder = RecordingEmbedder()
    result = embedder._executor.submit(embedder.embed_texts, ["a"]).result(timeout=5)
    embedder.close()
    assert result.shape == (1, 4)


async def test_the_event_loop_keeps_its_beat_while_the_worker_is_busy():
    embedder = RecordingEmbedder(held=True)
    loop = asyncio.get_running_loop()
    lags: list[float] = []
    enough = asyncio.Event()

    def tick(due: float) -> None:
        lags.append(loop.time() - due)
        if len(lags) >= 10:
            enough.set()
            return
        loop.call_later(0.005, tick, loop.time() + 0.005)

    task = asyncio.create_task(embedder.embed(["a"]))
    assert await asyncio.to_thread(embedder.entered.wait, 5)
    loop.call_later(0.005, tick, loop.time() + 0.005)
    await asyncio.wait_for(enough.wait(), 5)
    embedder.release.set()
    await task
    embedder.close()
    assert max(lags) < 0.05
