import threading
import time
from collections.abc import Callable

import numpy as np


class SilentSink:
    """Stand-in for `sounddevice.OutputStream` that discards audio at playback speed.

    `start()` begins a thread that calls `callback(outdata, frames, None, 0)` with a writable
    `blocksize x 1` float32 buffer every `blocksize / samplerate` seconds, each call due at a
    fixed offset from the start, and counts the frames the callback wrote. `frames_played`
    returns that count. `close()` joins the thread.
    """

    def __init__(
        self,
        *,
        samplerate: int,
        blocksize: int,
        device: str | int | None,
        channels: int,
        dtype: str,
        callback: Callable,
    ) -> None:
        self._period = blocksize / samplerate
        self._blocksize = blocksize
        self._callback = callback
        self._frames = 0
        self._halt = threading.Event()
        self._thread = threading.Thread(target=self._run, name="silent-sink", daemon=True)

    def start(self) -> None:
        """Starts consuming blocks."""
        self._thread.start()

    def stop(self) -> None:
        """Stops consuming blocks."""
        self._halt.set()

    def close(self) -> None:
        """Stops consumption and waits for the thread to end."""
        self._halt.set()
        if self._thread.is_alive():
            self._thread.join()

    @property
    def frames_played(self) -> int:
        """Returns the number of frames consumed so far."""
        return self._frames

    def _run(self) -> None:
        origin = time.monotonic()
        index = 0
        while not self._halt.is_set():
            outdata = np.zeros((self._blocksize, 1), np.float32)
            self._callback(outdata, self._blocksize, None, 0)
            self._frames += self._blocksize
            index += 1
            if self._halt.wait(max(0.0, origin + index * self._period - time.monotonic())):
                return
