import asyncio
import threading
import time
from collections import OrderedDict
from pathlib import Path

import numpy as np
from loguru import logger

EMBED_MODEL = "nomic-ai/nomic-embed-text-v1.5"
EMBED_REVISION = "e9b6763023c676ca8431644204f50c2b100d9aab"
EMBED_SNAPSHOT = Path("models--nomic-ai--nomic-embed-text-v1.5") / "snapshots" / EMBED_REVISION
MEMO_SIZE = 512


class Embedder:
    """Text embeddings from a fastembed model, as unit-length float32 vectors.

    Queries carry the `search_query: ` prefix and documents the `search_document: ` prefix that
    nomic-embed-text expects. The model builds once on the first load under a lock, and inference
    runs on a worker thread. A text embedded within the latest `MEMO_SIZE` texts returns its stored
    vector. The memo keys on the prefixed text, lives on the event loop's thread, and holds
    read-only vectors.
    """

    def __init__(self, model_name: str, cache_dir: Path | None) -> None:
        self._model_name = model_name
        self._cache_dir = None if cache_dir is None else str(cache_dir)
        self._model = None
        self._lock = threading.Lock()
        self._memo: OrderedDict[str, np.ndarray] = OrderedDict()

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
        """Returns the read-only embedding of a search query, shape `(dim,)`."""
        return (await self._vectors([f"search_query: {text}"]))[0]

    async def documents(self, texts: list[str]) -> np.ndarray:
        """Returns the embeddings of stored texts, shape `(len(texts), dim)`.

        An empty `texts` gives an empty array and leaves the model unloaded.
        """
        if not texts:
            return np.empty((0, 0), dtype=np.float32)
        return np.stack(await self._vectors([f"search_document: {text}" for text in texts]))

    async def _vectors(self, keys: list[str]) -> list[np.ndarray]:
        found = {key: self._memo[key] for key in keys if key in self._memo}
        missing = [key for key in dict.fromkeys(keys) if key not in found]
        if missing:
            started = time.perf_counter()
            vectors = await asyncio.to_thread(self._embed, missing)
            took_s = time.perf_counter() - started
            logger.debug("Embedder computed {} vectors: took_s={:.3f}", len(missing), took_s)
            vectors.setflags(write=False)
            found.update(zip(missing, vectors, strict=True))
        for key in dict.fromkeys(keys):
            self._memo[key] = found[key]
            self._memo.move_to_end(key)
        while len(self._memo) > MEMO_SIZE:
            self._memo.popitem(last=False)
        return [found[key] for key in keys]

    def embed_texts(self, texts: list[str]) -> np.ndarray:
        """Returns unit-length embeddings of `texts` as given, on the calling thread.

        The caller writes any task prefix itself; the memo stays out of this path.
        """
        return self._embed(texts)

    def _embed(self, texts: list[str]) -> np.ndarray:
        self.load()
        vectors = np.array(list(self._model.embed(texts)), dtype=np.float32)
        return vectors / np.linalg.norm(vectors, axis=1, keepdims=True)
