import threading
from collections.abc import Callable, Sequence

import numpy as np
from loguru import logger

from jarvis.audio.voice_processing_engine import VoiceProcessingEngine
from jarvis.config.audio_config import AudioConfig
from tools.echo_check.cue_timeline import CueTimeline

PLAY_RATE = 24000
BLOCK_FRAMES = 2400


class ProcessedRecorder:
    """Plays a signal and records the microphone through macOS voice processing.

    `record` starts a `VoiceProcessingEngine` built from the `AudioConfig` ducking, advanced
    ducking and gain-control values, plays `lead_s` seconds of silence, the 24 kHz float32
    `signal` and `tail_s` seconds of silence through its output stream, and collects the 16 kHz
    chunks of its input stream. The start order is the app's: `engine.start()`, then the output
    stream's `start` (the player plays), then the input stream's `start` (the tap installs).
    The recording runs until the played span ends and the engine stops afterwards. `cues` are
    `(seconds after the input stream starts, function)` pairs called on the calling thread.
    `record` returns the 16 kHz microphone samples, empty when the microphone delivered none.
    """

    def __init__(self, config: AudioConfig) -> None:
        self._config = config

    def record(
        self,
        signal: np.ndarray,
        lead_s: float,
        tail_s: float,
        cues: Sequence[tuple[float, Callable[[], None]]] = (),
    ) -> np.ndarray:
        """Returns the microphone samples recorded while `signal` plays."""
        config = self._config
        engine = VoiceProcessingEngine(
            config.ducking,
            config.advanced_ducking,
            config.agc,
            config.tap_timeout_s,
            lambda: logger.error("Microphone tap silent during the echo check"),
        )
        out = np.concatenate(
            (
                np.zeros(round(lead_s * PLAY_RATE), np.float32),
                signal.astype(np.float32),
                np.zeros(round(tail_s * PLAY_RATE), np.float32),
            )
        )
        chunks: list[np.ndarray] = []
        position = 0

        def play(outdata, frames, time, status):
            nonlocal position
            block = out[position : position + frames]
            outdata[:, 0] = 0.0
            outdata[: len(block), 0] = block
            position += frames

        def hear(indata, frames, time, status):
            chunks.append(indata[:, 0].copy())

        engine.start()
        try:
            speaker = engine.output_stream(
                samplerate=PLAY_RATE,
                blocksize=BLOCK_FRAMES,
                device=None,
                channels=1,
                dtype="float32",
                callback=play,
            )
            speaker.start()
            microphone = engine.input_stream(
                samplerate=16000,
                blocksize=512,
                device=None,
                channels=1,
                dtype="float32",
                callback=hear,
            )
            microphone.start()
            try:
                CueTimeline(threading.Event()).run(len(out) / PLAY_RATE, cues)
            finally:
                microphone.stop()
                speaker.close()
        finally:
            engine.stop()
        return np.concatenate(chunks) if chunks else np.zeros(0, np.float32)
