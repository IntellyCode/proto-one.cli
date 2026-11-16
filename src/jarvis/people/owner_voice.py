import numpy as np

from jarvis.contracts import SpeakerEmbedderPort
from jarvis.memory.person_store import OWNER
from jarvis.people.voice_gallery import VoiceGallery


class OwnerVoice:
    """Scores speech against the owner's voice profile with the speaker embedder."""

    def __init__(self, embedder: SpeakerEmbedderPort, gallery: VoiceGallery):
        self._embedder = embedder
        self._gallery = gallery

    def match(self, samples: np.ndarray) -> tuple[float, bool] | None:
        """Returns the cosine of 16 kHz float32 `samples` to the owner and whether it is known.

        The score is known at the owner's known floor; the result is None while the owner has
        no voice profile.
        """
        if not self._gallery.knows(OWNER):
            return None
        score = self._gallery.scores(self._embedder.embed(samples))[OWNER]
        return score, score >= self._gallery.high(OWNER)
