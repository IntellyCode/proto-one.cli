import numpy as np
import pytest
import sounddevice as sd
import soxr
from tools.echo_check.duplex_recorder import DuplexRecorder

RATE = 48000
PERIOD = 480
SHIFT = 2


class FakeTime:
    """The callback's time structure."""

    def __init__(self, adc: float, dac: float):
        self.inputBufferAdcTime = adc
        self.outputBufferDacTime = dac


class FakeDuplexStream:
    """Calls the callback once per period on start.

    The input repeats the output `SHIFT` periods later.
    """

    def __init__(self, callback, **options):
        self._callback = callback
        self.options = options
        self.closed = False

    def start(self):
        """Implements the stream method of that name."""
        history: list[np.ndarray] = []
        period = 0
        while True:
            indata = np.zeros((PERIOD, 1), np.float32)
            if len(history) >= SHIFT:
                indata[:, 0] = history[-SHIFT]
            outdata = np.zeros((PERIOD, 1), np.float32)
            time = FakeTime(period * PERIOD / RATE, period * PERIOD / RATE + 0.02)
            try:
                self._callback(indata, outdata, PERIOD, time, sd.CallbackFlags())
            except sd.CallbackStop:
                return
            history.append(outdata[:, 0].copy())
            period += 1

    def stop(self):
        """Implements the stream method of that name."""
        pass

    def close(self):
        """Implements the stream method of that name."""
        self.closed = True


def test_reference_is_the_played_signal_and_the_microphone_trails_it_by_two_periods():
    rng = np.random.default_rng(2)
    signal = (rng.standard_normal(24000) * 0.1).astype(np.float32)
    streams: list[FakeDuplexStream] = []

    def factory(**options):
        streams.append(FakeDuplexStream(**options))
        return streams[0]

    mic, ref, lag = DuplexRecorder(RATE, factory).record(signal, 0.1, 0.2)

    played = soxr.resample(signal, 24000, RATE)
    lead = round(0.1 * RATE)
    expected = soxr.resample(
        np.concatenate(
            (np.zeros(lead, np.float32), played, np.zeros(round(0.2 * RATE), np.float32))
        ),
        RATE,
        16000,
    )
    assert len(ref) == len(mic)
    assert np.allclose(ref[: len(expected)], expected[: len(ref)], atol=1e-3)
    shift = SHIFT * PERIOD * 16000 // RATE
    assert np.allclose(mic[shift:], ref[:-shift], atol=2e-3)
    assert not np.any(mic[:shift])
    assert lag == pytest.approx(0.02)
    assert streams[0].closed
    assert streams[0].options["samplerate"] == RATE
