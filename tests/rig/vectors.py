"""Embedder stand-in over the suite's `FakeEmbedder`."""

from pathlib import Path

from jarvis.contracts.records.weights import Weights
from tests.fakes.fake_embedder import FakeEmbedder


class Vectors(FakeEmbedder):
    """The embedder's interface, deterministic and weightless."""

    def __init__(self, *_):
        pass

    @property
    def weights(self) -> Weights:
        """Weights that are always present."""
        return Weights(name="embedder", repo="stand-in/vectors", folder=Path(__file__).parent)

    async def embed(self, texts):
        """The vectors of `texts`."""
        return self.embed_texts(texts)

    def load(self):
        """Loads nothing."""

    async def load_async(self):
        """Loads nothing."""

    def close(self):
        """Holds nothing."""
