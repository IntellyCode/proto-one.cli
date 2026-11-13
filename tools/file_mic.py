import threading
import time
from collections.abc import Callable

import numpy as np


class FileMic:
    """Stand-in for `sounddevice.InputStream` that plays a recorded waveform in real time.

    `start()` begins a thread that calls `callback(indata, frames, None, 0)` with one
    `blocksize x 1` float32 block every `blocksize / samplerate` seconds, each block due at a
    fixed offset from the start, so the delivery rate holds over long runs. The waveform's blocks
    come first, the last one padded with zeros; then `finished` is set and silent blocks continue
    until `stop()`. `close()` joins the thread.
    """

    def __init__(
        self,
        waveform: np.ndarray,
        finished: threading.Event,
        *,
        samplerate: int,
        blocksize: int,
        device: str | int | None,
        channels: int,
        dtype: str,
        callback: Callable,
    ) -> None:
        self._waveform = waveform
        self._finished = finished
        self._period = blocksize / samplerate
        self._blocksize = blocksize
        self._callback = callback
        self._halt = threading.Event()
        self._thread = threading.Thread(target=self._run, name="file-mic", daemon=True)

    def start(self) -> None:
        """Starts delivering blocks."""
        self._thread.start()

    def stop(self) -> None:
        """Stops delivering blocks."""
        self._halt.set()

    def close(self) -> None:
        """Stops delivery and waits for the thread to end."""
        self._halt.set()
        if self._thread.is_alive():
            self._thread.join()

    def _run(self) -> None:
        origin = time.monotonic()
        index = 0
        while not self._halt.is_set():
            block = np.zeros((self._blocksize, 1), np.float32)
            chunk = self._waveform[index * self._blocksize : (index + 1) * self._blocksize]
            block[: len(chunk), 0] = chunk
            self._callback(block, self._blocksize, None, 0)
            index += 1
            if index * self._blocksize >= len(self._waveform):
                self._finished.set()
            if self._halt.wait(max(0.0, origin + index * self._period - time.monotonic())):
                return
