import numpy as np
from numpy.lib.stride_tricks import sliding_window_view

SAMPLE_RATE = 16_000
WINDOW_S = 8
N_FFT = 400
HOP = 160
N_MELS = 80
NORM_EPS = 1e-7
MEL_FLOOR = 1e-10


class WhisperLogMel:
    """Whisper log-mel features of the last 8 s of 16 kHz audio, as Smart Turn v3 reads them.

    Audio shorter than 8 s is zero-padded at the front. The 8 s waveform is normalised to zero
    mean and unit variance, framed with a periodic Hann window (`n_fft` 400, hop 160, reflect
    padding at both ends) and projected onto 80 Slaney-normalised mel bins from 0 to 8 kHz. The
    log10 mel power is floored 8 decades below its peak and mapped by `(x + 4) / 4`.
    """

    def __init__(self):
        self._window = np.hanning(N_FFT + 1)[:-1]
        self._filters = _mel_filters()

    def __call__(self, audio: np.ndarray) -> np.ndarray:
        """Returns the float32 features of `audio`, shape `(80, 800)`."""
        n_samples = SAMPLE_RATE * WINDOW_S
        tail = audio[-n_samples:]
        samples = np.zeros(n_samples, np.float64)
        samples[n_samples - len(tail) :] = tail
        samples = (samples - samples.mean()) / np.sqrt(samples.var() + NORM_EPS)
        padded = np.pad(samples, N_FFT // 2, mode="reflect")
        frames = sliding_window_view(padded, N_FFT)[::HOP][:-1]
        power = np.abs(np.fft.rfft(frames * self._window, axis=-1)) ** 2
        log_mel = np.log10(np.maximum(MEL_FLOOR, power @ self._filters))
        log_mel = np.maximum(log_mel, log_mel.max() - 8.0)
        return ((log_mel.T + 4.0) / 4.0).astype(np.float32)


def _mel_filters() -> np.ndarray:
    fft_freqs = np.linspace(0, SAMPLE_RATE // 2, N_FFT // 2 + 1)
    mels = np.linspace(_hz_to_mel(0.0), _hz_to_mel(SAMPLE_RATE / 2), N_MELS + 2)
    edges = _mel_to_hz(mels)
    slopes = edges[np.newaxis, :] - fft_freqs[:, np.newaxis]
    widths = np.diff(edges)
    down = -slopes[:, :-2] / widths[:-1]
    up = slopes[:, 2:] / widths[1:]
    filters = np.maximum(0.0, np.minimum(down, up))
    return filters * (2.0 / (edges[2:] - edges[:-2]))


def _hz_to_mel(freq: float | np.ndarray) -> np.ndarray:
    freq = np.asarray(freq, np.float64)
    log_mel = 15.0 + np.log(np.maximum(freq, 1e-12) / 1000.0) * 27.0 / np.log(6.4)
    return np.where(freq >= 1000.0, log_mel, 3.0 * freq / 200.0)


def _mel_to_hz(mels: np.ndarray) -> np.ndarray:
    log_hz = 1000.0 * np.exp(np.log(6.4) / 27.0 * (mels - 15.0))
    return np.where(mels >= 15.0, log_hz, 200.0 * mels / 3.0)
