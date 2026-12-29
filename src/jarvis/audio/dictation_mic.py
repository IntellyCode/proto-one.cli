import asyncio
import contextlib
import time
from collections.abc import Callable, Coroutine
from typing import Any

import numpy as np
import sounddevice
from loguru import logger

from jarvis.audio.dictation import Dictation
from jarvis.audio.mic_stream import MicStream
from jarvis.audio.recognizer import Recognizer
from jarvis.bus import EventBus
from jarvis.contracts.events.vad_frame import VadFrame
from jarvis.contracts.records.word import Word

DEAF_S = 1.0
"""A microphone silent for this long delivers nothing any more, as after sleep or unplugging."""


class DictationMic:
    """The microphone of transcription by itself, heard only while a recording runs.

    `load` readies the recogniser and `open` the microphone, which stays open until `stop`, so a
    recording holds its first word. Between `start_dictation` and `finish_dictation` every block
    goes to a `Dictation` and publishes a `VadFrame` with its level; other blocks are dropped. A
    recording that finds the microphone delivering nothing opens it again first.

    Args:
        recognizer: Speech to text.
        bus: Receives the levels.
        correct: Returns the corrected text of recognised words.
        device: The input device, None for the system's default.
        stream_factory: Opens the input stream, shaped like `sounddevice.InputStream`.
    """

    def __init__(
        self,
        recognizer: Recognizer,
        bus: EventBus,
        correct: Callable[[list[Word]], str],
        device: str | int | None,
        stream_factory: Callable[..., Any] = sounddevice.InputStream,
    ):
        self._recognizer = recognizer
        self._bus = bus
        self._correct = correct
        self._mic = MicStream(device, self._on_block, stream_factory)
        self._dictation: Dictation | None = None
        self._heard = 0.0

    async def load(self):
        """Loads the recogniser on its thread."""
        self._loop = asyncio.get_running_loop()
        await asyncio.to_thread(self._recognizer.start, self._on_partial)

    def open(self):
        """Opens the microphone."""
        self._mic.start()
        self._heard = time.monotonic()

    async def stop(self):
        """Closes the microphone and ends the recogniser's thread."""
        try:
            self._mic.stop()
        finally:
            await asyncio.to_thread(self._recognizer.stop)

    def start_dictation(self):
        """Starts a recording."""
        if time.monotonic() - self._heard > DEAF_S:
            logger.warning("The microphone went silent; opening it again")
            with contextlib.suppress(Exception):
                self._mic.stop()
            self.open()
        self._dictation = Dictation(self._recognizer, self._correct)

    def finish_dictation(self) -> Coroutine[Any, Any, str]:
        """Ends the running recording at once and returns the coroutine of its whole text."""
        dictation, self._dictation = self._dictation, None
        return dictation.finish()

    def _on_block(self, block: np.ndarray, ts: float):
        self._heard = time.monotonic()
        self._loop.call_soon_threadsafe(self._hear, block, ts)

    def _on_partial(self, text: str, words: list[Word], *_: Any):
        self._loop.call_soon_threadsafe(self._commit, words)

    def _commit(self, words: list[Word]):
        if self._dictation is not None:
            self._dictation.partial(words)

    def _hear(self, block: np.ndarray, ts: float):
        if self._dictation is None:
            return
        self._dictation.feed(block, ts)
        rms = float(np.sqrt(np.mean(np.square(block))))
        self._bus.publish(VadFrame(ts=ts, prob=0.0, rms=rms, muted=False))
