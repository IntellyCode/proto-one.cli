"""Speech-to-text stand-in: reads the words coded into the audio."""

import numpy as np
from parakeet_mlx import AlignedResult, AlignedSentence, AlignedToken

RATE = 16_000
SOUND = 0.1


class Ears:
    """Plays Parakeet: streaming and batch passes over coded audio."""

    preprocessor_config = None

    def __init__(self, voices):
        self.voices = voices

    def hear(self, audio) -> AlignedResult:
        """The words coded in `audio`, with their times."""
        audio = np.asarray(audio, np.float32).ravel()
        runs = list(self.voices.runs(self.voices.codes(audio)))
        runs = [run for run in runs if run[0] not in self.voices.fillers or run is runs[-1]]
        tokens = [
            AlignedToken(
                id=0,
                text=" " + self._reading(word, audio[start + length :]),
                start=start / RATE,
                duration=length / RATE,
                confidence=0.3 if word in self.voices.unsure else 0.95,
            )
            for word, start, length in runs
        ]
        text = "".join(token.text for token in tokens).strip()
        sentences = [AlignedSentence(text=text, tokens=tokens)] if tokens else []
        return AlignedResult(text=text, sentences=sentences)

    def _reading(self, word: str, after) -> str:
        """`word` as this pass reads it, given the audio that follows it."""
        resumed = np.any((after > SOUND) & np.logical_or.accumulate(after < SOUND))
        return word if resumed else self.voices.misheard.get(word, word)

    def transcribe_stream(self, context_size, depth=1):
        """A streaming pass, as Parakeet's."""
        ears = self

        class Stream:
            def __enter__(self):
                self.audio = np.zeros(0, np.float32)
                return self

            def __exit__(self, *_):
                pass

            def add_audio(self, audio):
                self.audio = np.concatenate([self.audio, np.array(audio)])

            @property
            def result(self):
                return ears.hear(self.audio)

        return Stream()

    def generate(self, mel):
        """A batch pass over one window."""
        return [self.hear(np.array(mel))]
