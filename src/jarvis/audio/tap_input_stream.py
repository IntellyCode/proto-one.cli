"""Input stream over an audio tap, shaped like a sounddevice input stream."""

from collections.abc import Callable
from typing import Any

import sounddevice
import soxr

from jarvis.audio.avfaudio import channel

SAMPLE_RATE = 16000
TAP_BUFFER_SIZE = 1024


class TapInputStream:
    """Microphone input delivered from a tap on an `AVAudioNode`.

    `start` installs a tap of `TAP_BUFFER_SIZE` frames on bus 0 of `node`, maps channel 0
    through a resampler from `rate` to 16 kHz, and hands each non-empty chunk to `callback` as
    `(chunk, len(chunk), None, CallbackFlags())`. `stop` removes the tap.
    """

    def __init__(self, node: Any, rate: float, callback: Callable[..., None]):
        self._node = node
        self._rate = rate
        self._callback = callback
        self._resampler: soxr.ResampleStream | None = None

    def start(self):
        """Installs the tap and starts delivering blocks."""
        self._resampler = soxr.ResampleStream(self._rate, SAMPLE_RATE, 1, dtype="float32")
        self._node.installTapOnBus_bufferSize_format_block_(
            0, TAP_BUFFER_SIZE, None, self._tap
        )

    def stop(self):
        """Removes the tap."""
        self._node.removeTapOnBus_(0)

    def close(self):
        """Closes the stream; `stop` has removed the tap."""

    def _tap(self, buffer: Any, when: Any):
        chunk = self._resampler.resample_chunk(channel(buffer).copy())
        if chunk.size:
            self._callback(chunk.reshape(-1, 1), len(chunk), None, sounddevice.CallbackFlags())
