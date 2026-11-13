import asyncio
import threading
from pathlib import Path

import numpy as np
from loguru import logger

EMBED_MODEL = "nomic-ai/nomic-embed-text-v1.5"
EMBED_REVISION = "e9b6763023c676ca8431644204f50c2b100d9aab"
EMBED_SNAPSHOT = Path("models--nomic-ai--nomic-embed-text-v1.5") / "snapshots" / EMBED_REVISION


class Embedder:
    """Text embeddings from a fastembed model, as unit-length float32 vectors.

    Queries carry the `search_query: ` prefix and documents the `search_document: ` prefix that
    nomic-embed-text expects. The model builds once on the first load under a lock, and inference
    runs on a worker thread.
    """

    def __init__(self, model_name: str, cache_dir: Path | None) -> None:
        self._model_name = model_name
        self._cache_dir = None if cache_dir is None else str(cache_dir)
        self._model = None
        self._lock = threading.Lock()

    def load(self) -> None:
        """Builds the fastembed model on first use.

        `EMBED_REVISION`'s snapshot of `EMBED_MODEL` supplies the weights when cached.
        """
        with self._lock:
            if self._model is None:
                from fastembed import TextEmbedding

                snapshot = (
                    Path(self._cache_dir) / EMBED_SNAPSHOT
                    if self._cache_dir is not None and self._model_name == EMBED_MODEL
                    else None
                )
                if snapshot is not None and snapshot.is_dir():
                    self._model = TextEmbedding(
                        self._model_name,
                        cache_dir=self._cache_dir,
                        specific_model_path=str(snapshot),
                    )
                else:
                    logger.info("Embedding model loads from the hub's current revision")
                    self._model = TextEmbedding(self._model_name, cache_dir=self._cache_dir)

    async def query(self, text: str) -> np.ndarray:
        """Returns the embedding of a search query, shape `(dim,)`."""
        vectors = await asyncio.to_thread(self._embed, [f"search_query: {text}"])
        return vectors[0]

    async def documents(self, texts: list[str]) -> np.ndarray:
        """Returns the embeddings of stored texts, shape `(len(texts), dim)`.

        An empty `texts` gives an empty array and leaves the model unloaded.
        """
        if not texts:
            return np.empty((0, 0), dtype=np.float32)
        return await asyncio.to_thread(self._embed, [f"search_document: {text}" for text in texts])

    def _embed(self, texts: list[str]) -> np.ndarray:
        self.load()
        vectors = np.array(list(self._model.embed(texts)), dtype=np.float32)
        return vectors / np.linalg.norm(vectors, axis=1, keepdims=True)
