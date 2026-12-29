import json
import queue
import shutil
import threading
import time
from pathlib import Path
from typing import Any

import numpy as np
import soundfile
from loguru import logger

from jarvis.audio.mic_stream import SAMPLE_RATE

KEEP = 500
"""The utterance folders kept, for turn-taking measurements."""


class UtteranceDump:
    """Writes each utterance's audio and metadata under `root`, one folder per utterance.

    `write` queues an utterance's 16 kHz mono float audio and its metadata dict and returns at
    once; a daemon thread writes them as `audio.wav` and `meta.json` into the folder
    `<root>/<YYYYMMDD-HHMMSS>-<utterance_id>/`, the stamp being the local time of the metadata's
    `start_ts`, and keeps the newest `keep` folders of `root`.
    """

    def __init__(self, root: Path, keep: int = KEEP) -> None:
        self._root = root
        self._keep = keep
        self._queue: queue.SimpleQueue[tuple[np.ndarray, dict[str, Any]]] = queue.SimpleQueue()
        threading.Thread(target=self._drain, name="utterance-dump", daemon=True).start()

    def write(self, audio: np.ndarray, meta: dict[str, Any]) -> None:
        """Queues one utterance's audio and its metadata for writing."""
        self._queue.put((audio, meta))

    def _drain(self) -> None:
        while True:
            audio, meta = self._queue.get()
            try:
                self._save(audio, meta)
            except Exception:
                logger.exception("Utterance dump {} failed", meta["utterance_id"])

    def _save(self, audio: np.ndarray, meta: dict[str, Any]) -> None:
        stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(meta["start_ts"]))
        folder = self._root / f"{stamp}-{meta['utterance_id']}"
        folder.mkdir(parents=True)
        soundfile.write(folder / "audio.wav", audio, SAMPLE_RATE, subtype="FLOAT")
        (folder / "meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
        for old in sorted(path for path in self._root.iterdir() if path.is_dir())[: -self._keep]:
            shutil.rmtree(old)
        logger.debug("Utterance dump written to {}", folder)
