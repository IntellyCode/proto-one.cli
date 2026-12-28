"""Embedder stand-in over the suite's `FakeEmbedder`."""

from tests.fakes.fake_embedder import FakeEmbedder


class Vectors(FakeEmbedder):
    """The embedder's interface, deterministic and weightless."""

    def __init__(self, *_):
        pass

    async def embed(self, texts):
        """The vectors of `texts`."""
        return self.embed_texts(texts)

    def load(self):
        """Loads nothing."""

    async def load_async(self):
        """Loads nothing."""

    def close(self):
        """Holds nothing."""
