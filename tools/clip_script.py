from pathlib import Path

import numpy as np
import soundfile
from scipy.signal import resample_poly

SAMPLE_RATE = 16_000


class ClipScript:
    """A scripted microphone session: audio files joined by stretches of silence.

    `items` alternate freely between file paths and silence lengths in seconds; a path is
    appended as 16 kHz mono float32 audio, a number as that many seconds of zeros. `lead_s` of
    silence opens the session and `gap_s` separates two files that follow each other directly.
    `waveform()` returns the joined samples and `describe()` lists each item with its start and
    end in seconds from the session start.
    """

    def __init__(self, items: list[str], lead_s: float, gap_s: float) -> None:
        self._parts: list[tuple[str, np.ndarray]] = [("silence", _silence(lead_s))]
        previous_clip = False
        for item in items:
            if _is_number(item):
                self._parts.append(("silence", _silence(float(item))))
                previous_clip = False
                continue
            if previous_clip:
                self._parts.append(("silence", _silence(gap_s)))
            self._parts.append((Path(item).name, _load(Path(item))))
            previous_clip = True

    def waveform(self) -> np.ndarray:
        """Returns the whole session as 16 kHz mono float32 samples."""
        return np.concatenate([samples for _, samples in self._parts])

    def describe(self) -> list[tuple[str, float, float]]:
        """Returns `(name, start_s, end_s)` for every clip and silence, in order."""
        rows = []
        cursor = 0
        for name, samples in self._parts:
            rows.append((name, cursor / SAMPLE_RATE, (cursor + len(samples)) / SAMPLE_RATE))
            cursor += len(samples)
        return rows


def _is_number(text: str) -> bool:
    try:
        float(text)
    except ValueError:
        return False
    return True


def _silence(seconds: float) -> np.ndarray:
    return np.zeros(round(seconds * SAMPLE_RATE), np.float32)


def _load(path: Path) -> np.ndarray:
    samples, rate = soundfile.read(path, dtype="float32", always_2d=True)
    mono = samples.mean(axis=1)
    if rate != SAMPLE_RATE:
        mono = resample_poly(mono, SAMPLE_RATE, rate).astype(np.float32)
    return mono
