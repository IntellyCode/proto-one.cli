import queue
import shutil
import threading
import time
from pathlib import Path

import numpy as np
import soundfile
from loguru import logger

from jarvis.audio.echo_canceller import RATE

Blocks = list[tuple[np.ndarray, np.ndarray, np.ndarray]]

KEEP = 100
"""The span folders kept: diagnostic recordings of about 1 MB each."""


class EchoDump:
    """Writes the audio of each playback span under `root`, one folder per span.

    `write` queues a span's list of (microphone, reference, cleaned) blocks and returns at once; a
    daemon thread joins the blocks and writes them as `near.wav`, `reference.wav` and
    `cleaned.wav`, 16 kHz mono
    float, into the folder `<root>/<YYYYMMDD-HHMMSS>`, and keeps the newest `keep`
    folders of `root`.
    """

    def __init__(self, root: Path, keep: int = KEEP) -> None:
        self._root = root
        self._keep = keep
        self._queue: queue.SimpleQueue[tuple[str, Blocks]] = queue.SimpleQueue()
        threading.Thread(target=self._drain, name="echo-dump", daemon=True).start()

    def write(self, blocks: Blocks) -> None:
        """Queues the blocks of one span for writing."""
        self._queue.put((time.strftime("%Y%m%d-%H%M%S"), blocks))

    def _drain(self) -> None:
        while True:
            stamp, blocks = self._queue.get()
            try:
                self._save(stamp, blocks)
            except OSError:
                logger.exception("Echo dump {} failed", stamp)

    def _save(self, stamp: str, blocks: Blocks) -> None:
        signals = [np.concatenate(joined) for joined in zip(*blocks, strict=True)]
        folder = self._root / stamp
        suffix = 1
        while folder.exists():
            suffix += 1
            folder = self._root / f"{stamp}-{suffix}"
        folder.mkdir(parents=True)
        for name, samples in zip(("near", "reference", "cleaned"), signals, strict=True):
            soundfile.write(folder / f"{name}.wav", samples, RATE, subtype="FLOAT")
        for old in sorted(path for path in self._root.iterdir() if path.is_dir())[: -self._keep]:
            shutil.rmtree(old)
        logger.debug("Echo dump written to {}", folder)
