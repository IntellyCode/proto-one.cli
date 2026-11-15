import threading
from collections.abc import Iterator

import numpy as np
from loguru import logger

from jarvis.config.tts_config import TtsConfig
from jarvis.speech.audio_player import SAMPLE_RATE

WARM_TEXT = "Ready."
LANGUAGE = "english"


class QwenTtsEngine:
    """Qwen3-TTS synthesis cloning a voice of the voices folder, streamed as 24 kHz float32 chunks.

    `load` loads the model folder `tts.qwen_model`, reads the clip `<tts.qwen_voice>.wav` of
    `tts.voices_dir` once, averaged to mono and resampled to the model's rate, reads the words of
    `<tts.qwen_voice>.txt`, and speaks `WARM_TEXT` once, so the reference's encode and the first
    call's compile run at start. `synthesize` streams a clause with the prepared reference and the
    voice's words, one chunk per `tts.qwen_streaming_interval_s` seconds of audio, and ends at the
    next chunk once `stop` is set. Every method runs on the tts thread.
    """

    def __init__(self, config: TtsConfig):
        self._config = config

    def load(self) -> None:
        """Loads the model, prepares the reference clip and speaks the warm-up text.

        Checks that the model's rate is the player's 24 kHz.
        """
        import librosa
        import mlx.core as mx
        import soundfile
        from mlx_audio.tts.utils import load_model

        self._model = load_model(self._config.qwen_model)
        if self._model.sample_rate != SAMPLE_RATE:
            raise ValueError(
                f"Qwen3-TTS model rate {self._model.sample_rate} differs from the player's "
                f"{SAMPLE_RATE} Hz"
            )
        voices = self._config.voices_dir
        audio, rate = soundfile.read(
            voices / f"{self._config.qwen_voice}.wav", dtype="float32", always_2d=False
        )
        if audio.ndim > 1:
            audio = audio.mean(axis=1)
        if rate != self._model.sample_rate:
            audio = librosa.resample(audio, orig_sr=rate, target_sr=self._model.sample_rate)
        self._reference = mx.array(audio.astype(np.float32))
        self._text = (voices / f"{self._config.qwen_voice}.txt").read_text().strip()
        for _ in self.synthesize(WARM_TEXT, threading.Event()):
            pass
        logger.info(
            "Qwen3-TTS loaded from {} with voice {}",
            self._config.qwen_model,
            self._config.qwen_voice,
        )

    def synthesize(self, text: str, stop: threading.Event) -> Iterator[np.ndarray]:
        """Yields the audio of `text` chunk by chunk until it is complete or `stop` is set.

        Args:
            text: The clause to speak.
            stop: Ends generation at the next chunk once set.

        Yields:
            24 kHz float32 mono sample chunks.
        """
        results = self._model.generate(
            text=text,
            ref_audio=self._reference,
            ref_text=self._text,
            lang_code=LANGUAGE,
            stream=True,
            streaming_interval=self._config.qwen_streaming_interval_s,
            verbose=False,
        )
        try:
            for result in results:
                if stop.is_set():
                    return
                yield np.asarray(result.audio, dtype=np.float32).reshape(-1)
        finally:
            results.close()
