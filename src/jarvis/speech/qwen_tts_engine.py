import threading
import time
from collections.abc import Iterator

import numpy as np
from loguru import logger

from jarvis.config.tts_config import TtsConfig
from jarvis.speech.audio_player import SAMPLE_RATE

WARM_TEXT = "Ready."
LANGUAGE = "english"
GIGABYTE = 1_000_000_000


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
        self._first_clause_logged = False

    def load(self) -> None:
        """Loads the model, prepares the reference clip and speaks the warm-up text.

        Checks that the model's rate is the player's 24 kHz.
        """
        import librosa
        import mlx.core as mx
        import soundfile
        from mlx_audio.tts.utils import load_model

        before = mx.get_active_memory()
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
        started = time.perf_counter()
        self._first_clause_logged = True
        warm_audio = 0
        for chunk in self.synthesize(WARM_TEXT, threading.Event()):
            warm_audio += chunk.size
        self._first_clause_logged = False
        wall = time.perf_counter() - started
        if warm_audio == 0:
            raise ValueError("the Qwen warm-up produced no audio")
        logger.info(
            "Qwen3-TTS {} loaded from {} with voice {}: {:.2f} GB of MLX memory "
            "(peak {:.2f} GB), warm-up real-time factor {:.2f}",
            self._config.qwen_size,
            self._config.qwen_model,
            self._config.qwen_voice,
            (mx.get_active_memory() - before) / GIGABYTE,
            mx.get_peak_memory() / GIGABYTE,
            wall / (warm_audio / SAMPLE_RATE),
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
        started = time.perf_counter()
        audio = 0
        try:
            for result in results:
                if stop.is_set():
                    return
                chunk = np.asarray(result.audio, dtype=np.float32).reshape(-1)
                audio += chunk.size
                yield chunk
        finally:
            results.close()
        if audio > 0 and not self._first_clause_logged:
            self._first_clause_logged = True
            wall = time.perf_counter() - started
            logger.info(
                "Qwen3-TTS first clause: {:.2f} s of audio in {:.2f} s, real-time factor {:.2f}",
                audio / SAMPLE_RATE,
                wall,
                wall / (audio / SAMPLE_RATE),
            )
