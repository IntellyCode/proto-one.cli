"""Text-to-speech stand-in: each word becomes its level."""

import numpy as np

WORD_SAMPLES, GAP_SAMPLES = 1440, 240


class Mouth:
    """Plays the TTS engine, 70 ms per word at 24 kHz."""

    def __init__(self, voices, fault: Exception | None = None):
        self.voices = voices
        self.fault = fault

    def load(self):
        """Loads, or raises the scripted fault."""
        if self.fault:
            raise self.fault

    def synthesize(self, text: str, stop):
        """Yields one chunk per word."""
        for word in text.split():
            if stop.is_set():
                return
            chunk = np.zeros(WORD_SAMPLES + GAP_SAMPLES, np.float32)
            chunk[:WORD_SAMPLES] = self.voices.level(word)
            yield chunk
