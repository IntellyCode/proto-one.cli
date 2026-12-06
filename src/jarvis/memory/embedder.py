import threading
from pathlib import Path

import numpy as np
from loguru import logger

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

    The model loads once under a lock from `EMBED_REVISION`'s snapshot of `EMBED_MODEL` in
    `cache_dir` when present, from the hub otherwise. `embed_texts` runs the model on the calling
    thread and returns one row per text; each text is embedded as given, so the caller writes any
    task prefix, `CLASSIFICATION` for the address classifier.
    """

    def __init__(self, model_name: str, cache_dir: Path | None) -> None:
        self._model_name = model_name
        self._cache_dir = cache_dir
        self._model = None
        self._tokenizer = None
        self._lock = threading.Lock()

    def load(self) -> None:
        """Loads the model and its tokenizer on first use."""
        with self._lock:
            if self._model is None:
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

    def embed_texts(self, texts: list[str]) -> np.ndarray:
        """Returns the embeddings of `texts` as given, shape `(len(texts), 768)`.

        The computation runs on the calling thread.
        """
        self.load()
        return self._embed(texts)

    def _embed(self, texts: list[str]) -> np.ndarray:
        """Runs the model on `texts` and returns their float32 embeddings."""
        encoded = self._tokenizer(
            texts, return_tensors="mlx", padding=True, truncation=True, max_length=MAX_TOKENS
        )
        output = self._model(encoded["input_ids"], attention_mask=encoded["attention_mask"])
        return np.array(output.text_embeds, dtype=np.float32)
