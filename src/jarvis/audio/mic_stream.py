import time
from collections.abc import Callable
from typing import Any

import numpy as np
import sounddevice as sd
from loguru import logger

SAMPLE_RATE = 16000
BLOCK_SIZE = 512


class MicStream:
    """Microphone capture as 512-sample mono float32 blocks at 16 kHz.

    `on_block(block, ts)` runs on the PortAudio thread for every block, with `ts` the wall-clock
    time of the block's first sample.
    """

    def __init__(
        self,
        device: str | int | None,
        on_block: Callable[[np.ndarray, float], None],
        stream_factory: Callable[..., Any] = sd.InputStream,
    ):
        self._device = device
        self._on_block = on_block
        self._stream_factory = stream_factory
        self._stream: Any = None

    def start(self):
        """Opens the microphone and starts delivering blocks."""
        self._stream = self._stream_factory(
            samplerate=SAMPLE_RATE,
            blocksize=BLOCK_SIZE,
            device=self._device,
            channels=1,
            dtype="float32",
            callback=self._callback,
        )
        self._stream.start()

    def stop(self):
        """Stops delivery and closes the microphone when it is open."""
        stream, self._stream = self._stream, None
        if stream is None:
            return
        try:
            stream.stop()
        finally:
            stream.close()

    def _callback(self, indata: np.ndarray, frames: int, _time, status: sd.CallbackFlags):
        if status:
            logger.warning("Microphone status: {}", status)
        self._on_block(indata[:, 0].copy(), time.time() - frames / SAMPLE_RATE)
