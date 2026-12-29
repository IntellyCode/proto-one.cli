from typing import Protocol

import numpy as np

from jarvis.contracts.records.weights import Weights


class TextEmbedder(Protocol):
    """Text embeddings as unit-length float32 vectors, one row per text."""

    @property
    def weights(self) -> Weights:
        """The model files the engine runs on."""
        ...

    async def load_async(self) -> None:
        """Loads the model, once."""
        ...

    async def embed(self, texts: list[str]) -> np.ndarray:
        """Returns the embeddings of `texts` while the event loop continues."""
        ...

    def embed_texts(self, texts: list[str]) -> np.ndarray:
        """Returns the embeddings of `texts`; the caller waits."""
        ...

    def close(self) -> None:
        """Releases the engine."""
        ...
