import threading
from collections.abc import Iterator

import numpy as np
from loguru import logger

SAMPLE_RATE = 24_000
ONSET_THRESHOLD = 10 ** (-45 / 20)
ONSET_MARGIN_SAMPLES = SAMPLE_RATE * 20 // 1000


class PocketTtsEngine:
    """Pocket TTS synthesis in one voice, streamed as 24 kHz float32 chunks.

    `voice` is a Pocket TTS predefined voice name such as "alba" or the path of a WAV file to
    clone. `frames_after_eos` is the number of frames, at 12.5 per second, generated after end of
    speech in each clause; None uses the model's default. Each clause's audio starts 20 ms before
    its first raw sample above -45 dBFS; a clause with no such sample plays whole. Every method
    runs on the tts thread.
    """

    def __init__(self, voice: str, frames_after_eos: int | None):
        self._voice = voice
        self._frames_after_eos = frames_after_eos

    def load(self) -> None:
        """Loads the default English model and computes the voice state."""
        from pocket_tts import TTSModel

        self._model = TTSModel.load_model()
        self._state = self._model.get_state_for_audio_prompt(self._voice)
        logger.info("Pocket TTS loaded with voice {}", self._voice)

    def synthesize(self, text: str, stop: threading.Event) -> Iterator[np.ndarray]:
        """Yields the audio of `text` chunk by chunk until it is complete or `stop` is set.

        Args:
            text: The clause to speak.
            stop: Ends generation within one model step once set.

        Yields:
            24 kHz float32 mono sample chunks.
        """
        held: list[np.ndarray] = []
        onset_found = False
        for chunk in self._model.generate_audio_stream(
            self._state, text, frames_after_eos=self._frames_after_eos, stop=stop
        ):
            samples = chunk.numpy()
            if onset_found:
                yield samples
                continue
            held.append(samples)
            audio = np.concatenate(held)
            loud = np.flatnonzero(np.abs(audio) > ONSET_THRESHOLD)
            if loud.size:
                onset_found = True
                yield audio[max(0, int(loud[0]) - ONSET_MARGIN_SAMPLES) :]
        if not onset_found:
            yield from held
