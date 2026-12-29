import asyncio
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
from loguru import logger

from jarvis.contracts.records.weights import Weights

EMBED_MODEL = "mlx-community/embeddinggemma-300m-bf16"
EMBED_REVISION = "2f420efb007317a1ef2aa1608f87ef24226e6807"
EMBED_SNAPSHOT = (
    Path("models--mlx-community--embeddinggemma-300m-bf16") / "snapshots" / EMBED_REVISION
)
CLASSIFICATION = "task: classification | query: "
MAX_TOKENS = 512
# One short text the load embeds once, so the first real call runs on compiled kernels.
WARM_UP = CLASSIFICATION + "Hello there."


class Embedder:
    """Text embeddings from EmbeddingGemma on MLX, as unit-length float32 vectors.

    The model loads once from `EMBED_REVISION`'s snapshot of `EMBED_MODEL` in `cache_dir` when
    present, from the hub otherwise. One worker thread, `embedder`, runs every load and every
    embedding of the process, one at a time. `embed(texts)` awaits the worker; `embed_texts(texts)`
    and `load()` wait for it from synchronous code and run inline when called on the worker itself.
    Each text is embedded as given, so the caller writes any task prefix, `CLASSIFICATION` for the
    address classifier. `close()` stops the worker. Implements `TextEmbedder`.
    """

    NAME = "embedder"

    def __init__(self, model_name: str, cache_dir: Path | None) -> None:
        self._model_name = model_name
        self._cache_dir = cache_dir
        self._model = None
        self._tokenizer = None
        self._worker: int | None = None
        self._executor = ThreadPoolExecutor(
            max_workers=1, thread_name_prefix="embedder", initializer=self._claim_worker
        )

    @property
    def weights(self) -> Weights:
        """EmbeddingGemma's snapshot in the Hugging Face cache at `cache_dir`."""
        return Weights(
            name=self.NAME,
            repo=EMBED_MODEL,
            revision=EMBED_REVISION,
            folder=self._cache_dir / EMBED_SNAPSHOT,
            cache=self._cache_dir,
        )

    def load(self) -> None:
        """Loads the model and its tokenizer on the worker thread, once."""
        self._call(self._load)

    async def load_async(self) -> None:
        """Loads the model and its tokenizer on the worker thread, once, awaiting its end."""
        await asyncio.get_running_loop().run_in_executor(self._executor, self._load)

    async def embed(self, texts: list[str]) -> np.ndarray:
        """Returns the embeddings of `texts` as given, shape `(len(texts), 768)`.

        The computation runs on the worker thread while the event loop continues.
        """
        return await asyncio.get_running_loop().run_in_executor(
            self._executor, self._embed_loaded, texts
        )

    def embed_texts(self, texts: list[str]) -> np.ndarray:
        """Returns the embeddings of `texts` as given, shape `(len(texts), 768)`.

        The computation runs on the worker thread; the caller waits for it.
        """
        return self._call(self._embed_loaded, texts)

    def close(self) -> None:
        """Stops the worker thread after its queued work."""
        self._executor.shutdown(wait=True)

    def _claim_worker(self) -> None:
        self._worker = threading.get_ident()

    def _call[R](self, function: Callable[..., R], *args) -> R:
        """Runs `function` on the worker thread and returns its result."""
        if threading.get_ident() == self._worker:
            return function(*args)
        return self._executor.submit(function, *args).result()

    def _load(self) -> None:
        if self._model is not None:
            return
        from mlx_embeddings import load

        snapshot = (
            self._cache_dir / EMBED_SNAPSHOT
            if self._cache_dir is not None and self._model_name == EMBED_MODEL
            else None
        )
        if snapshot is not None and snapshot.is_dir():
            self._model, self._tokenizer = load(str(snapshot))
        else:
            logger.info("Embedding model loads from the hub's current revision")
            self._model, self._tokenizer = load(self._model_name)
        self._embed([WARM_UP])

    def _embed_loaded(self, texts: list[str]) -> np.ndarray:
        self._load()
        return self._embed(texts)

    def _embed(self, texts: list[str]) -> np.ndarray:
        """Runs the model on `texts` and returns their float32 embeddings."""
        encoded = self._tokenizer(
            texts, return_tensors="mlx", padding=True, truncation=True, max_length=MAX_TOKENS
        )
        output = self._model(encoded["input_ids"], attention_mask=encoded["attention_mask"])
        return np.array(output.text_embeds, dtype=np.float32)
