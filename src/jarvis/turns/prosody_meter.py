import librosa
import numpy as np

SAMPLE_RATE = 16_000
WINDOW_S = 0.5
FRAME_LENGTH = 1024
HOP_LENGTH = 160
F_MIN = 65.0
F_MAX = 400.0
MIN_VOICED_FRAMES = 5
LEVEL_FLOOR = 1e-10


class ProsodyMeter:
    """Final pitch slope and intensity drop over the last 0.5 s of 16 kHz speech.

    Pitch comes from librosa pYIN between 65 and 400 Hz on 64 ms frames every 10 ms; the slope is
    the least-squares line through the voiced frames in semitones. The intensity drop is the RMS
    level of the window's second half against its first, in dB. The first pYIN call compiles its
    kernels, so `warm()` runs once at start-up.
    """

    def measure(self, audio: np.ndarray) -> tuple[float | None, float]:
        """Returns the pitch slope in semitones per second and the RMS drop in dB.

        The slope is None when fewer than 5 frames are voiced.
        """
        window = audio[-round(WINDOW_S * SAMPLE_RATE) :]
        f0, voiced, _ = librosa.pyin(
            window,
            fmin=F_MIN,
            fmax=F_MAX,
            sr=SAMPLE_RATE,
            frame_length=FRAME_LENGTH,
            hop_length=HOP_LENGTH,
        )
        times = librosa.times_like(f0, sr=SAMPLE_RATE, hop_length=HOP_LENGTH)
        mask = voiced & np.isfinite(f0)
        slope = None
        if mask.sum() >= MIN_VOICED_FRAMES:
            slope = float(np.polyfit(times[mask], 12 * np.log2(f0[mask]), 1)[0])
        half = len(window) // 2
        drop = 20 * np.log10(_rms(window[half:]) / _rms(window[:half]))
        return slope, float(drop)

    def warm(self):
        """Runs one measurement on noise, which compiles pYIN."""
        noise = np.random.default_rng(0).normal(0, 0.1, round(WINDOW_S * SAMPLE_RATE))
        self.measure(noise.astype(np.float32))


def _rms(samples: np.ndarray) -> float:
    return float(np.sqrt(np.mean(np.square(samples)))) + LEVEL_FLOOR
