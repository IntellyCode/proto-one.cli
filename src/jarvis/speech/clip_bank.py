import threading

import numpy as np

from jarvis.speech.pocket_tts_engine import PocketTtsEngine

PHRASES = [
    "Hmm.",
    "Mm-hm.",
    "Right.",
    "Okay.",
    "Well.",
    "Ah.",
    "So.",
    "Let me think.",
    "Good question.",
    "Right, okay.",
    "Hmm, okay.",
    "Okay, so.",
]


class ClipBank:
    """Short filler clips rendered once in the configured voice and held in memory.

    A clip is named by its phrase.
    """

    def __init__(self) -> None:
        self._clips: dict[str, np.ndarray] = {}

    def render(self, engine: PocketTtsEngine, phrases: list[str]) -> None:
        """Synthesises every phrase in full and stores it under its own text."""
        unstopped = threading.Event()
        for phrase in phrases:
            self._clips[phrase] = np.concatenate(list(engine.synthesize(phrase, unstopped)))

    def pick(self, recent: list[str]) -> str:
        """Returns the clip used least recently in `recent`, oldest first; unused clips first.

        With more than ten clips, each pick differs from the last ten picks.
        """
        last_use = {name: i for i, name in enumerate(recent)}
        return min(self._clips, key=lambda name: last_use.get(name, -1))

    def samples(self, name: str) -> np.ndarray:
        """Returns the 24 kHz float32 samples of the named clip."""
        return self._clips[name]
