from typing import Protocol

import numpy as np


class SpeakerEmbedderPort(Protocol):
    """The local model that turns speech into a speaker embedding."""

    def embed(self, samples: np.ndarray) -> np.ndarray:
        """Returns the speaker embedding of 16 kHz float32 `samples`."""
        ...
