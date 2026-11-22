"""Input stream over an audio tap, shaped like a sounddevice input stream."""

from collections.abc import Callable
from typing import Any

import numpy as np
import sounddevice
import soxr
from loguru import logger

from jarvis.audio.avfaudio import channel
from jarvis.audio.tap_watchdog import TapWatchdog

SAMPLE_RATE = 16000
TAP_BUFFER_SIZE = 1024


class TapInputStream:
    """Microphone input delivered from a tap on an `AVAudioNode`.

    `start` installs a tap of `TAP_BUFFER_SIZE` frames on bus 0 of `node`, maps channel 0
    through a resampler from `rate` to 16 kHz, and hands each non-empty chunk to `callback` as
    `(chunk, len(chunk), None, CallbackFlags())`. The first tap buffer logs the node's channel
    count, rate and channel 0 RMS. `stop` removes the tap and releases the resampler; a tap buffer
    that arrives afterwards delivers nothing. With a `watchdog`, `start` arms it,
    each tap buffer beats it and `stop` disarms it. `rebind` moves the stream onto a new node
    and rate; the next `start` installs the tap there.
    """

    def __init__(
        self,
        node: Any,
        rate: float,
        callback: Callable[..., None],
        watchdog: TapWatchdog | None = None,
    ):
        self._node = node
        self._rate = rate
        self._callback = callback
        self._watchdog = watchdog
        self._resampler: soxr.ResampleStream | None = None
        self._logged = False

    def start(self):
        """Installs the tap and starts delivering blocks."""
        self._resampler = soxr.ResampleStream(self._rate, SAMPLE_RATE, 1, dtype="float32")
        self._logged = False
        if self._watchdog is not None:
            self._watchdog.arm()
        self._node.installTapOnBus_bufferSize_format_block_(
            0, TAP_BUFFER_SIZE, None, self._tap
        )

    def stop(self):
        """Removes the tap and releases the resampler."""
        if self._watchdog is not None:
            self._watchdog.disarm()
        self._node.removeTapOnBus_(0)
        self._resampler = None

    def rebind(self, node: Any, rate: float):
        """Points the stream at `node` delivering at `rate`."""
        self._node = node
        self._rate = rate

    def close(self):
        """Closes the stream; `stop` has removed the tap."""

    def _tap(self, buffer: Any, when: Any):
        resampler = self._resampler
        if resampler is None:
            return
        if self._watchdog is not None:
            self._watchdog.beat()
        samples = channel(buffer)
        if not self._logged:
            self._logged = True
            rms = float(np.sqrt(np.mean(samples**2)))
            logger.info(
                "Microphone tap: {} channels at {} Hz, channel 0 RMS {:.4f}",
                buffer.format().channelCount(),
                self._rate,
                rms,
            )
        chunk = resampler.resample_chunk(samples.copy())
        if chunk.size:
            self._callback(chunk.reshape(-1, 1), len(chunk), None, sounddevice.CallbackFlags())
