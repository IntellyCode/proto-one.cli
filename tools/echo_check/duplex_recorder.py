import threading
from collections.abc import Callable, Sequence
from typing import Any

import numpy as np
import sounddevice as sd
import soxr
from loguru import logger

from tools.echo_check.cue_timeline import CueTimeline

PLAY_RATE = 24000
OUT_RATE = 16000
FINISH_WAIT_S = 5.0


class DuplexRecorder:
    """Plays a signal and records the microphone on one duplex stream of the default devices.

    `record` resamples the 24 kHz float32 `signal` to the stream rate with `soxr` and plays
    `lead_s` seconds of silence, the signal and `tail_s` seconds of silence. One callback
    carries the microphone block and the output block of each period, and `record` keeps both
    with the callback's `inputBufferAdcTime` and `outputBufferDacTime`. It returns the
    microphone and the played samples resampled to 16 kHz, equal in length and aligned period by
    period (both empty when the stream delivered no period), and the hardware lag, the mean of
    the DAC time minus the ADC time over the periods in seconds. `cues` are `(seconds after the
    stream starts, function)` pairs called on the calling thread while the stream runs.
    `stream_factory` builds the stream and takes the keyword arguments of `sounddevice.Stream`.
    """

    def __init__(
        self, samplerate: int, stream_factory: Callable[..., Any] = sd.Stream
    ) -> None:
        self._rate = samplerate
        self._stream_factory = stream_factory

    def record(
        self,
        signal: np.ndarray,
        lead_s: float,
        tail_s: float,
        cues: Sequence[tuple[float, Callable[[], None]]] = (),
    ) -> tuple[np.ndarray, np.ndarray, float]:
        """Plays `signal` between the lead and the tail and returns `(mic16k, ref16k, lag_s)`."""
        rate = self._rate
        played = soxr.resample(signal.astype(np.float32), PLAY_RATE, rate)
        lead = np.zeros(round(lead_s * rate), np.float32)
        tail = np.zeros(round(tail_s * rate), np.float32)
        out = np.concatenate((lead, played, tail))
        mic_blocks: list[np.ndarray] = []
        ref_blocks: list[np.ndarray] = []
        lags: list[float] = []
        done = threading.Event()
        position = 0

        def callback(indata, outdata, frames, time, status):
            nonlocal position
            if status:
                logger.warning("Duplex stream status: {}", status)
            block = out[position : position + frames]
            outdata[:, 0] = 0.0
            outdata[: len(block), 0] = block
            mic_blocks.append(indata[:, 0].copy())
            ref_blocks.append(outdata[:, 0].copy())
            lags.append(time.outputBufferDacTime - time.inputBufferAdcTime)
            position += frames
            if position >= len(out):
                done.set()
                raise sd.CallbackStop

        stream = self._stream_factory(
            samplerate=rate, channels=1, dtype="float32", callback=callback
        )
        stream.start()
        try:
            CueTimeline(done).run(len(out) / rate + FINISH_WAIT_S, cues)
        finally:
            try:
                stream.stop()
            finally:
                stream.close()
        if not mic_blocks:
            return np.zeros(0, np.float32), np.zeros(0, np.float32), 0.0
        mic = soxr.resample(np.concatenate(mic_blocks), rate, OUT_RATE)
        ref = soxr.resample(np.concatenate(ref_blocks), rate, OUT_RATE)
        return mic, ref, float(np.mean(lags))
