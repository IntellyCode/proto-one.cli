import time
from collections.abc import Callable
from typing import Any

import numpy as np
import sounddevice as sd
from loguru import logger

from jarvis.audio.stamped_time import StampedTime

SAMPLE_RATE = 16000
BLOCK_SIZE = 512


class MicStream:
    """Microphone capture as 512-sample mono float32 blocks at 16 kHz.

    Callbacks may carry any frame count. Whole 512-sample blocks leave the front of the pending
    samples, and the remainder waits for the next callback. `on_block(block, ts)` runs on the
    PortAudio thread for every block, with `ts` the wall-clock time of the block's first sample:
    the callback's `StampedTime` when the stream delivers one, the arrival time less the pending
    samples otherwise.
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
        self._pending = np.zeros(0, dtype=np.float32)
        self._front_ts = 0.0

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
        self._pending = np.zeros(0, dtype=np.float32)
        if stream is None:
            return
        try:
            stream.stop()
        finally:
            stream.close()

    def _callback(self, indata: np.ndarray, _frames: int, time_info, status: sd.CallbackFlags):
        if status:
            logger.warning("Microphone status: {}", status)
        self._pending = np.concatenate((self._pending, indata[:, 0]))
        if isinstance(time_info, StampedTime):
            self._front_ts = time_info.ts - (len(self._pending) - len(indata)) / SAMPLE_RATE
        else:
            self._front_ts = time.time() - len(self._pending) / SAMPLE_RATE
        while len(self._pending) >= BLOCK_SIZE:
            self._on_block(self._pending[:BLOCK_SIZE].copy(), self._front_ts)
            self._pending = self._pending[BLOCK_SIZE:]
            self._front_ts += BLOCK_SIZE / SAMPLE_RATE
