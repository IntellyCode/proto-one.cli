import asyncio
from pathlib import Path

import numpy as np
from fastembed import TextEmbedding


class Embedder:
    """Text embeddings from a fastembed model, as unit-length float32 vectors.

    Queries carry the `search_query: ` prefix and documents the `search_document: ` prefix that
    nomic-embed-text expects. Inference runs on a worker thread.
    """

    def __init__(self, model_name: str, cache_dir: Path | None):
        cache = None if cache_dir is None else str(cache_dir)
        self._model = TextEmbedding(model_name, cache_dir=cache)

    async def query(self, text: str) -> np.ndarray:
        """Returns the embedding of a search query, shape `(dim,)`."""
        vectors = await asyncio.to_thread(self._embed, [f"search_query: {text}"])
        return vectors[0]

    async def documents(self, texts: list[str]) -> np.ndarray:
        """Returns the embeddings of stored texts, shape `(len(texts), dim)`."""
        return await asyncio.to_thread(self._embed, [f"search_document: {text}" for text in texts])

    def _embed(self, texts: list[str]) -> np.ndarray:
        vectors = np.array(list(self._model.embed(texts)), dtype=np.float32)
        return vectors / np.linalg.norm(vectors, axis=1, keepdims=True)
